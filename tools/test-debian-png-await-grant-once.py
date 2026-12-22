from pathlib import Path
from unittest.mock import Mock
import runpy
import unittest

f=runpy.run_path(str(Path(__file__).with_name("debian-png-await-grant-once.py")))["await_grant"]

class Await(unittest.TestCase):
    def test_retries_absent_grant_and_pre_stage_fault_then_stops_on_success(self):
        invoke=Mock(side_effect=[3,5,0])
        self.assertEqual(f(1100,invoke,clock=Mock(side_effect=[1000,1000,1001,1016,1017,1032]),sleep=Mock()),0)
        self.assertEqual(invoke.call_count,3)

    def test_uncertain_or_invalid_never_retried(self):
        for rc in (2,4,1):
            invoke=Mock(return_value=rc)
            self.assertEqual(f(1100,invoke,clock=lambda:1000,sleep=Mock()),rc)
            invoke.assert_called_once()

    def test_expired_window_never_initiates_another_attempt(self):
        invoke=Mock(return_value=3)
        self.assertEqual(f(1010,invoke,clock=Mock(side_effect=[1000,1000,1001,1010]),sleep=Mock()),3)
        invoke.assert_called_once()
        with self.assertRaises(ValueError):f(999,invoke,clock=lambda:1000,sleep=Mock())
        with self.assertRaises(ValueError):f(9000,invoke,clock=lambda:1000,sleep=Mock())

if __name__=="__main__":unittest.main()
