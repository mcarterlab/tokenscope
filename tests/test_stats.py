"""Percentiles and spread, pinned against values computed by hand."""

import unittest

from tokenscope import stats


class PercentileTest(unittest.TestCase):
    def test_median_of_odd_count_is_the_middle_value(self):
        self.assertEqual(stats.percentile([5, 1, 3], 50), 3.0)

    def test_median_of_even_count_interpolates(self):
        self.assertEqual(stats.percentile([1, 2, 3, 4], 50), 2.5)

    def test_p0_is_the_minimum_and_p100_is_the_maximum(self):
        values = [9, 2, 7]
        self.assertEqual(stats.percentile(values, 0), 2.0)
        self.assertEqual(stats.percentile(values, 100), 9.0)

    def test_p10_of_eleven_points_is_the_second_smallest(self):
        self.assertEqual(stats.percentile(list(range(11)), 10), 1.0)

    def test_single_value_answers_every_percentile(self):
        for p in (0, 10, 50, 99, 100):
            self.assertEqual(stats.percentile([4.0], p), 4.0)

    def test_empty_input_is_an_error_not_a_zero(self):
        # A zero here would silently become "0 tokens per second" in a report.
        with self.assertRaises(ValueError):
            stats.percentile([], 50)
        with self.assertRaises(ValueError):
            stats.median([])

    def test_percentile_out_of_range_is_rejected(self):
        with self.assertRaises(ValueError):
            stats.percentile([1, 2], 101)


class SpreadTest(unittest.TestCase):
    def test_sample_stdev_of_known_values(self):
        self.assertAlmostEqual(stats.stdev([2, 4, 4, 4, 5, 5, 7, 9]), 2.13809, places=5)

    def test_stdev_of_one_value_is_zero(self):
        self.assertEqual(stats.stdev([3.0]), 0.0)

    def test_stdev_of_identical_values_is_zero(self):
        self.assertEqual(stats.stdev([3.0, 3.0, 3.0]), 0.0)

    def test_summarise_carries_count_and_ends(self):
        s = stats.summarise([10.0, 20.0, 30.0])
        self.assertEqual(s["n"], 3)
        self.assertEqual(s["median"], 20.0)
        self.assertEqual(s["min"], 10.0)
        self.assertEqual(s["max"], 30.0)
        self.assertAlmostEqual(s["stdev"], 10.0)

    def test_summarise_refuses_empty(self):
        with self.assertRaises(ValueError):
            stats.summarise([])


if __name__ == "__main__":
    unittest.main()
