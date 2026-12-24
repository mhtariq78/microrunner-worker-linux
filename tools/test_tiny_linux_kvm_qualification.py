import importlib.util
import gzip
import stat
import os
import subprocess
import sys
import unittest
from pathlib import Path

P = Path(__file__).with_name("tiny-linux-kvm-qualification.py")
S = importlib.util.spec_from_file_location("tiny_kvm", P)
M = importlib.util.module_from_spec(S)
S.loader.exec_module(M)
NONCE = "ab" * 16


class TinyQualificationTests(unittest.TestCase):
    def test_qemu_command_is_kvm_only_offline_no_host_exports(self):
        argv = M.command(Path("/usr/bin/qemu-system-x86_64"), Path("/kernel"), Path("/initrd"), 128)
        self.assertIn("q35,accel=kvm,dump-guest-core=off", argv)
        self.assertEqual(argv[argv.index("-nic") + 1], "none")
        self.assertEqual(argv[argv.index("-monitor") + 1], "none")
        self.assertEqual(argv[argv.index("-display") + 1], "none")
        self.assertIn("-nodefaults", argv)
        for forbidden in ("tcg", "-drive", "-netdev", "-virtfs", "-device", "-vnc",
                          "-spice", "-fsdev", "-qmp", "-chardev", "-daemonize"):
            self.assertNotIn(forbidden, " ".join(argv))
        for bad in (True, 1, -1, 1024, "128"):
            with self.assertRaises(ValueError):
                M.command(Path("/qemu"), Path("/kernel"), Path("/initrd"), bad)

    def test_headroom_includes_worker_and_qemu_reserve(self):
        self.assertTrue(M.capacity_ok(128, 2, 896, 2048))
        self.assertFalse(M.capacity_ok(128, 2, 895, 2048))
        self.assertFalse(M.capacity_ok(128, 1, 5000, 2048))
        self.assertFalse(M.capacity_ok(128, 2, 5000, 2047))
        for bad in (None, True, "128", 64):
            self.assertFalse(M.capacity_ok(bad, 2, 5000, 2048))

    def test_serial_overlay_is_exact_and_deterministic(self):
        old = b"tty1::respawn:/sbin/getty -nl /sbin/autologin 38400 tty1\n"
        source = gzip.compress(M.cpio_member("etc/inittab", stat.S_IFREG | 0o644, old, 1)
                              + M.cpio_member("TRAILER!!!", 0, b"", 2), mtime=0)
        result = M.derived_initrd(source)
        self.assertEqual(result, M.derived_initrd(source))
        self.assertTrue(result.startswith(source))
        self.assertIn(b"ttyS0::respawn:/bin/sh -i\n", gzip.decompress(result[len(source):]))
        bad = gzip.compress(M.cpio_member("etc/inittab", stat.S_IFREG | 0o644, b"unknown", 1), mtime=0)
        with self.assertRaises(ValueError):
            M.derived_initrd(bad)

    @unittest.skipUnless(os.name == "posix", "Linux cgroup test")
    def test_unbounded_direct_execution_rejected(self):
        with self.assertRaises(PermissionError):
            M.constrained_cgroup(128)
    def test_terminal_echo_cannot_prove_success(self):
        self.assertFalse(M.proof_seen(M.challenge_line(NONCE), NONCE))
        self.assertFalse(M.proof_seen(("prefix MR_TINY_" + NONCE + "_OK\n").encode(), NONCE))
        self.assertTrue(M.proof_seen(("boot\r\nMR_TINY_" + NONCE + "_OK\r\n").encode(), NONCE))
        with self.assertRaises(ValueError):
            M.challenge_line("$(touch /tmp/test)")

    @unittest.skipUnless(os.name == "posix", "Linux lifecycle test")
    def test_guest_receipt_and_process_reaping(self):
        # A synthetic serial peer, NOT a real VM; validates the host parser and cleanup.
        script = ("import sys,time; sys.stdin.readline(); sys.stdin.readline(); "
                  "print('MR_TINY_" + NONCE + "_OK', flush=True); time.sleep(20)")
        result = M.probe_guest([sys.executable, "-c", script], NONCE, timeout=5)
        self.assertTrue(result["boot_proof"])
        self.assertTrue(result["cleanup_confirmed"])
        self.assertLess(result["elapsed_ms"], 8000)

    @unittest.skipUnless(os.name == "posix", "Linux lifecycle test")
    def test_timeout_kills_guest(self):
        result = M.probe_guest([sys.executable, "-c", "import time; time.sleep(20)"], NONCE, timeout=.3)
        self.assertFalse(result["boot_proof"])
        self.assertTrue(result["cleanup_confirmed"])

    @unittest.skipUnless(os.name == "posix", "Linux lifecycle test")
    def test_serial_flood_kills_guest(self):
        with self.assertRaisesRegex(RuntimeError, "Serial output limit"):
            M.probe_guest([sys.executable, "-c", "import sys,time;sys.stdout.write('X'*1100000);sys.stdout.flush();time.sleep(20)"],
                          NONCE, timeout=5)


if __name__ == "__main__":
    unittest.main()
