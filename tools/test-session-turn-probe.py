#!/usr/bin/env python3
"""Offline probe tests; optional real coturn in an isolated loopback namespace."""
import hashlib
import importlib.util
from importlib.machinery import SourceFileLoader
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import unittest

loader=SourceFileLoader("mr_session_turn_probe",str(Path(__file__).with_name("session-turn-probe.py")))
spec=importlib.util.spec_from_loader(loader.name,loader)
probe=importlib.util.module_from_spec(spec);sys.modules[spec.name]=probe;loader.exec_module(probe)
class Primitive(unittest.TestCase):
    def test_authenticated_framing(self):
        key=b"fixture";tid=b"t"*12
        data=probe.message(0x0103,tid,[(probe.REALM,b"realm")],key)
        self.assertEqual(probe.unpack(data,key)[2][probe.REALM],b"realm")
        modified=bytearray(data);modified[24]^=1
        with self.assertRaises(probe.Held):probe.unpack(bytes(modified),key)
        with self.assertRaises(probe.Held):probe.unpack(probe.message(0x0103,tid,[]),key)
        with self.assertRaises(probe.Held):probe.unpack(probe.message(0x0103,tid,[(probe.REALM,b"a"),(probe.REALM,b"b")],key),key)
    def test_xor_address_round_trip(self):
        peer=("192.0.2.2",49220)
        self.assertEqual(probe.address(probe.xor_addr(peer)),peer)
        with self.assertRaises(probe.Held):probe.address(b"invalid")
    def test_short_lived_distinct_credentials(self):
        now=int(time.time());endpoint=probe.Endpoint("127.0.0.1",13478,"127.0.0.1",49220,49231)
        a=probe.Credential("fixture-a","fixture-a",now+60)
        b=probe.Credential("fixture-b","fixture-b",now+60)
        probe.valid(endpoint,(a,b),now)
        with self.assertRaises(probe.Held):probe.valid(endpoint,(a,a),now)
        with self.assertRaises(probe.Held):probe.valid(endpoint,(a,probe.Credential("fixture-b","fixture-b",now+1000)),now)
        with self.assertRaises(probe.Held):probe.valid(endpoint,(a,probe.Credential("fixture-b","fixture-b",now-1)),now)
    @unittest.skipUnless(os.environ.get("MR_TURN_TEST_PORTABLE"),"isolated coturn fixture not supplied")
    def test_real_reciprocal_coturn_and_refusals(self):
        self.assertNotEqual(os.geteuid(),0)
        self.assertEqual({name for _,name in socket.if_nameindex()},{"lo"})
        root=Path(os.environ["MR_TURN_TEST_PORTABLE"]).resolve(strict=True)
        binary=root/"usr/bin/turnserver"
        # Already checksum-staged Ubuntu coturn 4.6.1 artifact, not a new install.
        self.assertEqual(hashlib.sha256(binary.read_bytes()).hexdigest(),"3f624addec795714b48a2d9ee7c2cfe95480b793b1961a0cce0f97c0c359a1d9")
        env=os.environ|{"LD_LIBRARY_PATH": str(root/"usr/lib/x86_64-linux-gnu")}
        with tempfile.TemporaryDirectory(prefix="mr-turn-probe-") as temp:
            work=Path(temp);cfg=work/"turn.conf"
            cfg.write_text(f"""listening-ip=127.0.0.1
listening-port=13478
relay-ip=127.0.0.1
min-port=49220
max-port=49231
realm=mr-isolated-test.invalid
lt-cred-mech
fingerprint
user=fixture-a:fixture-a-password
user=fixture-b:fixture-b-password
userdb={work}/turn.sqlite
pidfile={work}/turn.pid
no-tls
no-dtls
no-udp
no-tcp-relay
no-cli
no-multicast-peers
allow-loopback-peers
relay-threads=1
log-file=stdout
simple-log
""")
            with (work/"relay.log").open("w+") as log:
                turn=subprocess.Popen([str(binary),"-c",str(cfg)],cwd=work,env=env,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT)
                try:
                    for _ in range(50):
                        if turn.poll() is not None:self.fail("Fixture exited")
                        try:
                            with socket.create_connection(("127.0.0.1",13478),timeout=.1):break
                        except OSError:time.sleep(.1)
                    else:self.fail("Fixture listener unavailable")
                    now=int(time.time())
                    endpoint=probe.Endpoint("127.0.0.1",13478,"127.0.0.1",49220,49231)
                    a=probe.Credential("fixture-a","fixture-a-password",now+120)
                    b=probe.Credential("fixture-b","fixture-b-password",now+120)
                    self.assertIs(probe.probe(endpoint,(a,b)),True)
                    # A wrong password or foreign pinned relay address is never a pass.
                    with self.assertRaises((OSError,probe.Held)):
                        probe.probe(endpoint,(a,probe.Credential("fixture-b","wrong",now+120)))
                    with self.assertRaises(probe.Held):
                        probe.probe(probe.Endpoint("127.0.0.1",13478,"192.0.2.2",49220,49231),(a,b))
                    self.assertIs(probe.probe(endpoint,(a,b)),True)
                finally:
                    turn.terminate()
                    try:turn.wait(timeout=5)
                    except subprocess.TimeoutExpired:turn.kill();turn.wait(timeout=3)


if __name__=="__main__": unittest.main()
