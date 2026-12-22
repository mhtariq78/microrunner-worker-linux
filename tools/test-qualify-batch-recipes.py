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
    def parse(self,rows=None):
        return api["parse"](json.dumps({"schema":1,"worker":"a"*32,"build":"b"*64,"recipes":self.rows if rows is None else rows}).encode())
    def test_three_exact_scopes(self):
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
    def test_reader_caps_stdout(self):
        import tempfile,sys
        with tempfile.TemporaryDirectory() as td:
            f=Path(td)/"in";f.write_bytes(b"x")
            out=api["bounded"]((sys.executable,"-c","print('ok')"),f,3)
            self.assertEqual(out,b"ok\n")
            with self.assertRaises(ValueError):
                api["bounded"]((sys.executable,"-c","import sys;sys.stdout.write('x'*4100000)"),f,3)
if __name__=="__main__":unittest.main()
