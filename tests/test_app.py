import unittest
from app import checked_range

class BoundsTests(unittest.TestCase):
    def test_valid(self):
        self.assertEqual(checked_range(75, 120, 45, 200), 120)

    def test_long_clip_rejected(self):
        with self.assertRaises(ValueError):
            checked_range(75, 121, 45, 200)

    def test_clamp_rounding(self):
        self.assertEqual(checked_range(99, 100.02, 2, 100), 100)

    def test_invalid_start(self):
        with self.assertRaises(ValueError):
            checked_range(100, 101, 45, 100)
