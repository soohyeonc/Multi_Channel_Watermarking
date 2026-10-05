"""Protect denominator handling and empirical ROC thresholds in paper mapping."""
import unittest

from scripts.audit_paper import count_outcomes, stored_score_metrics


class PaperAuditTests(unittest.TestCase):
    def test_ineligible_rows_are_excluded_from_denominator(self):
        self.assertEqual(count_outcomes([{'result': '1'}, {'result': ''}, {'result': '0'}], 'result'), (1, 2))
        self.assertEqual(count_outcomes([{'result': ''}], 'result'), (0, 0))

    def test_missing_or_invalid_observations_do_not_become_exclusions(self):
        with self.assertRaises(KeyError):
            count_outcomes([{}], 'result')
        with self.assertRaises(ValueError):
            count_outcomes([{'result': 'error'}], 'result')

    def test_threshold_ties_do_not_exceed_false_positive_budget(self):
        auc, tp, n = stored_score_metrics([3, 2, 1], [2, 0], budget=0.25)
        self.assertAlmostEqual(auc, 0.75)
        self.assertEqual((tp, n), (1, 3))


if __name__ == '__main__':
    unittest.main()
