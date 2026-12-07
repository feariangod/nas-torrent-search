import importlib.util
from pathlib import Path
import subprocess
import tempfile
import unittest
spec=importlib.util.spec_from_file_location('cmp',Path(__file__).resolve().parents[1]/'scripts/compare_install.py');cmp=importlib.util.module_from_spec(spec);spec.loader.exec_module(cmp)
class InstallParity(unittest.TestCase):
    def test_parity_and_drift(self):
        with tempfile.TemporaryDirectory() as d:
            repo=Path(d)/'repo';repo.mkdir(); dest=Path(d)/'installed';dest.mkdir()
            def git(*args): subprocess.run(['git','-C',str(repo),*args],check=True,capture_output=True)
            git('init');(repo/'SKILL.md').write_text('guide');(repo/'helper').write_text('script');git('add','SKILL.md','helper');git('-c','user.name=test','-c','user.email=test@example.invalid','commit','-m','fixture')
            (dest/'SKILL.md').write_text('guide');(dest/'helper').write_text('script');(dest/'__pycache__').mkdir();(dest/'__pycache__/test.pyc').write_bytes(b'cache')
            self.assertTrue(cmp.compare(repo,'HEAD',dest)['match']);(dest/'helper').unlink();(dest/'SKILL.md').write_text('changed');(dest/'local.env').write_text('dummy'); diff=cmp.compare(repo,'HEAD',dest)
            self.assertFalse(diff['match']);self.assertEqual(diff['missing'],['helper']);self.assertEqual(diff['changed'],['SKILL.md']);self.assertEqual(diff['extra'],['local.env'])
            (dest/'helper').symlink_to(repo/'helper');self.assertIn('helper',cmp.compare(repo,'HEAD',dest)['changed'])
