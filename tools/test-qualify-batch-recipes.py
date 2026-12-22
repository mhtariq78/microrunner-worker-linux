import copy,json,runpy,unittest
from pathlib import Path
api=runpy.run_path(str(Path(__file__).with_name("qualify-batch-recipes.py")))

class UnifiedQualificationPlan(unittest.TestCase):
    def setUp(self):
        self.rows=[]
        for i,(service,variant) in enumerate(api["SUPPORTED"]):
            self.rows.append(dict(service=service,variant=variant,manifest="e"*64,release="f"*64,image="sha256:"+"a"*64,archive=f"archive-{i}.tar",
                                  archive_sha256="b"*64,fixture=f"fixture-{i}.json",fixture_sha256="c"*64,
                                  output_sha256="d"*64,memory_mib=128,cpu_milli=1000,seconds=20))
            if service=="word-to-pdf":self.rows[-1].update(memory_mib=512,fixture_sha256=api["WORD"]["INPUT_SHA"],output_mode=api["WORD"]["MODE"])
    def parse(self,rows=None):
        return api["parse"](json.dumps({"schema":1,"worker":"a"*32,"build":"b"*64,"recipes":self.rows if rows is None else rows}).encode())
    def test_four_exact_scopes(self):
        self.assertEqual(self.parse(),self.rows)
        self.assertEqual(api["SUPPORTED"][("image-reducer","still-image-to-png-v1")],["--decode"])
    def test_duplicate_or_parked_scope(self):
        with self.assertRaises(ValueError):self.parse([self.rows[0],self.rows[0]])
        r=dict(self.rows[0],service="data-to-excel")
        with self.assertRaises(ValueError):self.parse([r])
    def test_no_remote_commands_or_paths(self):
        for bad in (dict(image="docker.io/untrusted"),dict(archive="../secret"),dict(fixture="/etc/shadow"),
                    dict(seconds=61),dict(memory_mib=True),dict(argv=["--privileged"]),dict(service=[])):
            r=dict(self.rows[0],**bad)
            with self.assertRaises(ValueError):self.parse([r])
    def test_word_exact_only_and_runtime_parity(self):
        r=self.rows[-1];args=api["runtime_args"](("podman",),"fixture",r)
        for arg in ("--user=65534:65534","--tmpfs=/tmp:rw,nosuid,nodev,noexec,size=128m,mode=1777","--memory=512m"):self.assertIn(arg,args)
        disk,ram=api["capacity_requirements"](208172544,r)
        self.assertEqual(disk,758735360);self.assertEqual(ram,2048)
        for extra in (dict(memory_mib=128),dict(fixture_sha256="0"*64),dict(output_mode="raw"),dict(variant="arbitrary-docx")):
            with self.assertRaises(ValueError):self.parse([dict(r,**extra)])
    def test_word_metadata_normalization_preserves_other_bytes(self):
        fp=api["WORD"]["fingerprint"]
        def pdf(date,ident,check,body=b"content"):return b"%PDF-1.7\n"+body+b"\n"+b"".join(b"<xmp:"+f+b">"+date+b"</xmp:"+f+b">" for f in (b"CreateDate",b"ModifyDate",b"MetadataDate"))+b"/CreationDate(D:20261222120000Z')\n/ID [ <"+ident+b">\n<"+ident+b"> ]\n/DocChecksum /"+check+b"\n%%EOF"
        a=pdf(b"2026-12-22T12:00:00Z",b"A"*32,b"B"*32)
        b=pdf(b"2026-12-22T13:00:00Z",b"C"*32,b"D"*32)
        self.assertEqual(fp(a),fp(b));self.assertNotEqual(fp(a),fp(pdf(b"2026-12-22T12:00:00Z",b"A"*32,b"B"*32,b"corrupt")))
        with self.assertRaises(ValueError):fp(b"%PDF-1.7\n%%EOF")
    def test_reader_caps_stdout(self):
        import tempfile,sys
        with tempfile.TemporaryDirectory() as td:
            f=Path(td)/"in";f.write_bytes(b"x")
            out=api["bounded"]((sys.executable,"-c","print('ok')"),f,3)
            self.assertEqual(out,b"ok\n")
            with self.assertRaises(ValueError):
                api["bounded"]((sys.executable,"-c","import sys;sys.stdout.write('x'*4100000)"),f,3)
if __name__=="__main__":unittest.main()
