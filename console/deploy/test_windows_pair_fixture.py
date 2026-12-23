'''Disposable WSL loopback fixture for Windows portable pairing helper.
Never invoke on a production Worker; ports must be unused, temporary keys only.
'''
import importlib.util,os,socket,ssl,subprocess,sys,tempfile,time
from pathlib import Path
from ipaddress import IPv4Network
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from test_lab_local_admin_pairing import cert
from lab_local_admin_pairing import PairingSession
from local_admin_trust import Store
spec=importlib.util.spec_from_file_location("access",Path(__file__).with_name("worker-admin-access.py"))
access=importlib.util.module_from_spec(spec);spec.loader.exec_module(access)

def main():
    if "microsoft" not in Path("/proc/sys/kernel/osrelease").read_text().lower() or os.geteuid()==0:raise ValueError("Nonroot disposable WSL only")
    out=Path(sys.argv[1]).resolve(strict=True)
    if not out.is_dir() or not out.name.startswith("mr-windows-pair-fixture-") or "/AppData/Local/Temp/" not in out.as_posix():raise ValueError("Disposable Windows temp folder required")
    for port in (18799,18800):
        with socket.socket() as probe:probe.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1);probe.bind(("127.0.0.1",port))
    exe=os.environ["MR_HTTPS_EXECUTABLE"];bundle=os.environ["MR_SHARED_DIST"]
    with tempfile.TemporaryDirectory() as d:
        root=Path(d);cakey=ec.generate_private_key(ec.SECP256R1());ca=cert(cakey,None,cakey,"Disposable Windows test CA")
        key=ec.generate_private_key(ec.SECP256R1());leaf=cert(cakey,ca,key,"127.0.0.1",server=True)
        legacy=ec.generate_private_key(ec.SECP256R1());old=cert(legacy,None,legacy,"Disposable prior CA")
        (root/"server.pem").write_bytes(leaf.public_bytes(serialization.Encoding.PEM))
        p=root/"server.key";p.write_bytes(key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()));p.chmod(0o600)
        (root/"operator-ca.pem").write_bytes(old.public_bytes(serialization.Encoding.PEM))
        (root/"operator-pins").write_text("1"*64+"\n")
        process=None;issues=0
        def restart():
            nonlocal process,issues
            if process:process.terminate();process.wait(timeout=5);process.stderr.close()
            process=subprocess.Popen([exe,"serve-https","127.0.0.1","127.0.0.1",bundle,str(root/"server.pem"),str(root/"server.key"),str(root/"operator-ca.pem"),str(root/"operator-pins")],stderr=subprocess.PIPE,text=True)
            if "https://127.0.0.1:18799/" not in process.stderr.readline():raise RuntimeError("Fixture viewer did not start")
            issues+=1
        store=Store(root,os.geteuid(),restart);worker="a"*32
        session=PairingSession(worker,"127.0.0.1",18800,ca.public_bytes(serialization.Encoding.DER),lambda w,n:w==worker,lambda der,now:store.issue(der,now,return_issuer=True))
        # Wrong trust fixture must be rejected by Windows BEFORE its token is transmitted.
        inv=session.invitation
        from dataclasses import replace
        wrong=replace(inv,ca_der=old.public_bytes(serialization.Encoding.DER))
        (out/"wrong.txt").write_text(wrong.payload(),encoding="utf-8")
        (out/"invite.txt").write_text(inv.payload(),encoding="utf-8")
        ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);ctx.load_cert_chain(root/"server.pem",root/"server.key")
        srv=access.PrivatePairServer(("127.0.0.1",18800),access.handler_for(session,"127.0.0.1:18800"),ctx,IPv4Network("127.0.0.0/8"));srv.timeout=.5
        print("WINDOWS_PAIR_FIXTURE_READY",flush=True)
        try:
            until=time.monotonic()+90
            while time.monotonic()<until and not (out/"done").exists():srv.handle_request()
            if issues!=1 or session._result is None:raise RuntimeError("Expected exactly one locally issued test certificate")
            print("WINDOWS_PAIR_FIXTURE_SINGLE_ISSUE_PASS",flush=True)
        finally:
            srv.server_close()
            if process:process.terminate();process.wait(timeout=5);process.stderr.close()
if __name__=="__main__":main()
