"""Regression checks for the release's cache and accounting boundaries."""
import contextlib
import csv
import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from eval import attack_llm, evaluation_mc_codenet as evaluator
from baselines.ACW import acw_baseline_full as acw
from core.ecc import experiment_key
from core.watermarker_mc import MultiChannelWatermarker

ROOT = Path(__file__).resolve().parents[1]


class CacheTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name)
        attack_llm._cache_mem.clear()

    def cache(self, name, result):
        path = self.path / name
        path.write_text(json.dumps({'id': dict(watermarked_src='x = 1',
                                              refactored_src=result, model='gpt-4.1')}))
        return path

    def test_distinct_cache_paths_are_not_mixed(self):
        first = self.cache('first.json', 'x=1')
        second = self.cache('second.json', 'x = 1\n')
        self.assertEqual(attack_llm.attack_llm_refactor('x = 1', 'id', first), 'x=1')
        self.assertEqual(attack_llm.attack_llm_refactor('x = 1', 'id', second), 'x = 1\n')

    def test_cache_miss_never_contacts_provider_without_opt_in(self):
        with patch.object(attack_llm, '_call_gpt') as provider:
            with self.assertRaises(FileNotFoundError):
                attack_llm.attack_llm_refactor('x = 1', 'id', self.path / 'missing.json')
            provider.assert_not_called()

    def test_cache_rejects_wrong_input_or_model(self):
        path = self.cache('bound.json', 'x=1')
        with self.assertRaises(ValueError):
            attack_llm.attack_llm_refactor('x = 2', 'id', path)
        with self.assertRaises(ValueError):
            attack_llm.attack_llm_refactor('x = 1', 'id', path, model='gpt-4o-mini')

    def test_provider_failure_is_not_cached_as_an_unchanged_attack(self):
        path = self.path / 'failed.json'
        with patch.object(attack_llm, '_call_gpt', side_effect=RuntimeError('unavailable')):
            with self.assertRaises(RuntimeError):
                attack_llm.attack_llm_refactor('x = 1', 'id', path, allow_api=True)
        self.assertFalse(path.exists())


class AccountingTests(unittest.TestCase):
    def test_acw_service_failure_is_not_a_negative_detection(self):
        with patch.object(acw, 'acw_apply_transforms', side_effect=RuntimeError('service unavailable')):
            with self.assertRaises(RuntimeError):
                acw.acw_detect('x = 1')
            with self.assertRaises(RuntimeError):
                acw.process_one_file(('example', 'x = 1'))

    def test_failure_after_mc_attacks_does_not_leave_orphan_counts(self):
        # Use real cohort inputs and real MC attacks; inject one late failure in
        # the original comparator, which caused the historical JSON/CSV mismatch.
        data = json.loads((ROOT / 'data/D32.json').read_text())
        with (ROOT / 'results/ours/attack_sweep/compact_t2_D32_results.csv').open() as stream:
            cohort = [r for r in csv.DictReader(stream) if r['orig_no_attack'] != ''][:3]
        original_embed = evaluator.Watermarker.embed
        calls = 0

        def fail_once(instance, source, payload):
            nonlocal calls
            calls += 1
            if calls == 1:
                raise ValueError('injected failure after MC attacks')
            return original_embed(instance, source, payload)

        with tempfile.TemporaryDirectory() as directory:
            temp = Path(directory)
            dataset = temp / 'input.json'
            dataset.write_text(json.dumps({r['file']: data[r['file']] for r in cohort}))
            args = SimpleNamespace(data=str(dataset), t=2, samples=2, no_llm=True,
                                   msg_chars=4, bits_per_char=6, code='compact',
                                   curve='legacy', llm_cache=None, out=str(temp), prefix='test')
            with patch.object(evaluator.Watermarker, 'embed', fail_once), contextlib.redirect_stdout(io.StringIO()):
                evaluator.evaluate(args)
            summary = json.loads((temp / 'test_summary.json').read_text())
            with (temp / 'test_results.csv').open() as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual(summary['total'], 2)
            self.assertEqual(summary['errors'], 1)
            self.assertEqual(len(rows), 2)
            for attack, counts in summary['mc_results'].items():
                values = [row['mc_' + attack] for row in rows]
                self.assertEqual(counts, dict(ok=values.count('1'), fail=values.count('0')))


class HistoricalProfileTests(unittest.TestCase):
    def test_historical_profile_matches_a_distinguishing_cached_input(self):
        identifier = 'p00035/s067473331'
        data = json.loads((ROOT / 'data/cohorts/llm_gpt35.json').read_text())
        cache = json.loads((ROOT / 'artifacts/llm_rewriting/gpt35.json').read_text())
        expected = cache[identifier.split('/')[-1]]['watermarked_src']
        current = MultiChannelWatermarker(t=8, key=experiment_key('legacy'))
        historical = MultiChannelWatermarker(t=8, key=experiment_key('legacy'), assignment='uniform_legacy')
        self.assertNotEqual(current.embed(data[identifier], 'gpt4')[0], expected)
        self.assertEqual(historical.embed(data[identifier], 'gpt4')[0], expected)
        result = historical.detect(expected)
        self.assertTrue(result.success)
        self.assertEqual(result.recovered_name, 'gpt4')


if __name__ == '__main__':
    unittest.main()
