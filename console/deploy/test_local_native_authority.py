import unittest
from local_native_authority import native_peer,CGROUP,process_parent
def fake_read(pid,name):
    if name=="cgroup":return "0::/user.slice/user-123.slice/session-1.scope\n"
    parent={77:66,66:55,55:1,99:1}.get(pid,1)
    return str(pid)+" (name with ) tricky) S "+str(parent)+" "+"0 "*25
class Native(unittest.TestCase):
    def test_only_actual_service_descendant_or_exact_cgroup(self):
        self.assertTrue(native_peer(77,123,123,lambda:55,fake_read))
        self.assertFalse(native_peer(99,123,123,lambda:55,fake_read))
        self.assertFalse(native_peer(77,124,123,lambda:55,fake_read))
        self.assertFalse(native_peer(77,0,0,lambda:55,fake_read))
        self.assertFalse(native_peer(77,123,123,lambda:None,fake_read))
        self.assertTrue(native_peer(77,123,123,lambda:55,lambda p,n:"0::"+CGROUP+"\n"))
        self.assertFalse(native_peer(77,123,123,lambda:None,lambda p,n:"0::"+CGROUP+"\n"))
        self.assertFalse(native_peer(99,123,123,lambda:55,lambda p,n:"0::"+CGROUP+"-fake\n"))
    def test_parse_process_parent(self):
        self.assertEqual(process_parent(fake_read(77,"stat"),77),66)
        with self.assertRaises(ValueError):process_parent(fake_read(77,"stat"),99)
if __name__=="__main__":unittest.main()
