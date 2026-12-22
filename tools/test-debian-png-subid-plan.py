import runpy
import unittest
from pathlib import Path
m = runpy.run_path(str(Path(__file__).with_name("debian-png-subid-plan.py")))
plan, user = m["plan"], m["USER"]


class SubIdPlan(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(plan([[], []], 984, [], 100000, 600100000), (100000, 165535))

    def test_other_mapping(self):
        self.assertEqual(plan([[("other", 100000, 165536)], []], 984, [], 100000, 600100000), (165536, 231071))

    def test_existing_host_id(self):
        self.assertEqual(plan([[], []], 984, [(100002, 100003)], 100000, 600100000), (165536, 231071))

    def test_existing_valid(self):
        self.assertIsNone(plan([[(user, 100000, 165536)], [(user, 100000, 165536)]], 984, [], 100000, 600100000))

    def test_partial_holds(self):
        with self.assertRaises(ValueError):
            plan([[(user, 100000, 165536)], []], 984, [], 100000, 600100000)

    def test_overlap_holds(self):
        with self.assertRaises(ValueError):
            plan([[(user, 100000, 165536), ("other", 100001, 165537)], [(user, 100000, 165536)]], 984, [], 100000, 600100000)


if __name__ == "__main__":
    unittest.main()
