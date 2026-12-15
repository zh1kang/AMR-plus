"""Tests of feedback_ablations.py."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import feedback_ablations as F  # noqa: E402


def runs(values, valid=True):
    return [{"repo": f"r{i}", "repetition": n, "valid": valid, "x": value}
            for i in range(F.REPOSITORIES) for n, value in enumerate(values)]


class PerRepository(unittest.TestCase):
    def test_repeats_are_averaged_in_each_repository(self):
        self.assertEqual(F.per_repository(runs([0.2, 0.4]), "x")["r3"], 0.30000000000000004)

    def test_an_unequal_number_of_runs_is_an_error(self):
        with self.assertRaises(SystemExit):
            F.per_repository(runs([0.2, 0.4])[:-1], "x")

    def test_an_invalid_run_is_an_error(self):
        with self.assertRaises(SystemExit):
            F.per_repository(runs([0.2], valid=False), "x")


class Difference(unittest.TestCase):
    def test_a_constant_difference_has_an_interval_without_width(self):
        without = {f"r{i}": 0.5 for i in range(F.REPOSITORIES)}
        with_ = {repo: 0.75 for repo in without}
        self.assertEqual(F.difference(without, with_), ("+25.00 [25.00, 25.00]", "16/0/0"))


if __name__ == "__main__":
    unittest.main()
