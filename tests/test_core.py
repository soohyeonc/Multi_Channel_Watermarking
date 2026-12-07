"""Unit tests for the watermark core and the released evaluation data."""
import ast
import json
import sys
import unittest
import warnings
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import guards as G  # noqa: E402
from core import channels as CH  # noqa: E402
from core.ecc import experiment_key  # noqa: E402
from core.watermarker_mc import MultiChannelWatermarker  # noqa: E402
from eval import attacks as A  # noqa: E402


def setUpModule():
    # The evaluation key uses a small test curve; its point-reuse warning is expected.
    warnings.filterwarnings('ignore', message='Requested .*points but curve order')
    warnings.filterwarnings('ignore', category=SyntaxWarning)


def watermarker(scalar=7, t=2, guards=True):
    return MultiChannelWatermarker(t=t, code='compact', key=experiment_key('legacy', scalar),
                                   assignment='coverage', guards=guards)


def sample_files(n=40):
    data = json.loads((ROOT / 'data/D152.json').read_text())
    return list(data.values())[:n]


class RoundTrip(unittest.TestCase):
    def setUp(self):
        self.wm = watermarker()
        self.marked = []
        for src in sample_files():
            try:
                self.marked.append(self.wm.embed(src, 'gpt4')[0])
            except ValueError:
                continue
        self.assertGreater(len(self.marked), 20)

    def test_clean_recovery(self):
        for m in self.marked:
            r = self.wm.detect(m)
            self.assertTrue(r.success)
            self.assertEqual(r.recovered_name, 'gpt4')

    def test_output_parses(self):
        for m in self.marked:
            ast.parse(m)

    def test_formatting_invariance(self):
        for m in self.marked[:10]:
            noisy = '# comment\n\n' + m.replace('\n', '\n\n', 3) + '\n# trailing\n'
            self.assertEqual(self.wm.detect(noisy).recovered_name, 'gpt4')

    def test_wrong_key_does_not_recover(self):
        for scalar in (11, 23, 999):
            wrong = watermarker(scalar=scalar)
            for m in self.marked[:10]:
                r = wrong.detect(m)
                self.assertFalse(r.success and r.recovered_name == 'gpt4')

    def test_attacks_keep_valid_python(self):
        for m in self.marked[:10]:
            for name in ('aug_assign', 'compare_dir', 'equality_dir', 'list_comp', 'ternary',
                         'operand_order', 'empty_coll', 'none_check', 'struct_all'):
                ast.parse(getattr(A, 'attack_' + name)(m))
            ast.parse(A.attack_rename(m, 4))


class Guards(unittest.TestCase):
    def operand_sites(self, src):
        with G.enabled(True):
            canon = CH.normalize_structural(src)
            return [s for s in CH.extract_structural_sites(canon) if s.channel.value == 'operand_order']

    def test_numeric_operands_are_carriers(self):
        self.assertTrue(self.operand_sites('def f(n):\n    x = int(n)\n    return x + 1\n'))

    def test_string_concatenation_is_not_a_carrier(self):
        self.assertFalse(self.operand_sites("def f(a):\n    s = str(a)\n    return s + 'x'\n"))

    def test_dynamic_name_access_disables_renaming(self):
        src = ('def total_sum(values):\n    running_total = 0\n    for item_value in values:\n'
               '        running_total = running_total + item_value\n    print(locals())\n'
               '    return running_total\n') * 3
        wm = watermarker()
        try:
            marked = wm.embed(src, 'gpt4')[0]
        except ValueError:
            return   # too little capacity once renaming is disabled, which is also correct
        self.assertIn('running_total', marked)


class EvaluationSets(unittest.TestCase):
    def test_sets_reference_released_files(self):
        sets = json.loads((ROOT / 'data/cohorts/evaluation_sets.json').read_text())
        self.assertEqual(len(sets), 9)
        for name, spec in sets.items():
            pool = json.loads((ROOT / spec['source']).read_text())
            self.assertEqual(len(spec['files']), 250, name)
            self.assertTrue(all(e['file'] in pool for e in spec['files']), name)


if __name__ == '__main__':
    unittest.main()
