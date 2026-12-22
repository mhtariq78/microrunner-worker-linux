from pathlib import Path
import runpy
import unittest
m=runpy.run_path(str(Path(__file__).with_name("debian-batch-agreements.py")))
W="1"*32

class Test(unittest.TestCase):
    def test_exact_worker_and_revision_required(self):
        q=m["request"](W,["image-reducer","word-to-pdf"],[],5)
        self.assertEqual(q["worker"],W)
        for args in ((None,["image-reducer"],[],5),(W,["data-to-excel"],[],5),(W,["word-to-pdf"],["word-to-pdf"],5),(W,["image-reducer"],[],True)):
            with self.assertRaises(ValueError):m["request"](*args)
    def test_projection_only_approved_fields_and_selection(self):
        req=m["request"](W,["image-reducer"],[],5)
        data={"state":"agreements_view","worker_id":W,"credential":"must not escape","agreements":{"revision":6,"rows":[
            {"id":"image-reducer","agreed":True,"eligible":True,"token":"secret"},
            {"id":"data-to-excel","agreed":False,"eligible":False}]}}
        self.assertEqual(m["project"](data,req,W),{"worker":W,"revision":6,"rows":[{"id":"image-reducer","agreed":True,"eligible":True}]})
        data["agreements"]["rows"][0]["agreed"]=False
        with self.assertRaises(ValueError):m["project"](data,req,W)
    def test_status_is_nonmutating_and_wrong_worker_rejected(self):
        req=m["request"](None,[],[],None)
        self.assertEqual(req,{"action":"agreements"})
        with self.assertRaises(ValueError):
            m["project"]({"state":"agreements_view","worker_id":"2"*32,"agreements":{"revision":0,"rows":[]}},req,W)

if __name__=="__main__":unittest.main()
