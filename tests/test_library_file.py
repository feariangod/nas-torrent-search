import hashlib
from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from library_file import land


class Landing(unittest.TestCase):
    def test_complete_flow(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); lib=root/'lib'; lib.mkdir(); src=root/'demo.txt'; src.write_bytes(b'demo'); h=hashlib.sha256(b'demo').hexdigest()
            self.assertEqual('planned',land(src,lib,h)); self.assertFalse((lib/src.name).exists())
            self.assertEqual('landed_verified',land(src,lib,h,True)); self.assertEqual('already_verified',land(src,lib,h,True))
            self.assertEqual((lib/src.name).read_bytes(), b'demo'); self.assertEqual(len(list(lib.iterdir())),1)
            (lib/src.name).write_bytes(b'other')
            with self.assertRaises(ValueError): land(src,lib,h,True)
            self.assertEqual((lib/src.name).read_bytes(), b'other')
    def test_invalid_source_and_destination(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); lib=root/'lib'; lib.mkdir(); src=root/'src'; src.write_bytes(b'good'); h=hashlib.sha256(b'good').hexdigest()
            with self.assertRaises(ValueError): land(src,lib,'0'*64,True)
            (lib/'src').symlink_to(src)
            with self.assertRaises(OSError): land(src,lib,h,True)
