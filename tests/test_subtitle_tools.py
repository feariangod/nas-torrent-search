import subprocess
import tempfile
import unittest
from pathlib import Path
import shutil
import sys
ROOT=Path(__file__).resolve().parents[1]
class Timing(unittest.TestCase):
    def test_timeline(self):
        with tempfile.TemporaryDirectory() as d:
            srt=ROOT/'fixtures/timing.srt'; changed=Path(d)/'shift.srt'
            changed.write_text(srt.read_text(encoding='utf8').replace('00:00:00,','00:00:01,'), encoding='utf-16')
            p=subprocess.run([sys.executable,str(ROOT/'scripts/subtitle_offset_compare.py'),str(srt),str(srt)],capture_output=True,text=True,check=True)
            self.assertIn('median    : +0.000s',p.stdout)
            # One cue per side isolates sign convention from nearest-neighbour ambiguity.
            ref=Path(d)/'ref.srt';ref.write_text(srt.read_text(encoding='utf8').split('\n\n')[0],encoding='utf8');changed.write_text(ref.read_text(encoding='utf8').replace('00:00:00,','00:00:01,'),encoding='utf-16')
            p=subprocess.run([sys.executable,str(ROOT/'scripts/subtitle_offset_compare.py'),str(ref),str(changed)],capture_output=True,text=True,check=True)
            self.assertIn('median    : +1.000s',p.stdout)
    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'),'requires FFmpeg tools')
    def test_scoring(self):
        with tempfile.TemporaryDirectory() as d:
            movie=Path(d)/'demo.mkv'
            subprocess.run(['ffmpeg','-loglevel','error','-f','lavfi','-i','color=s=32x32:r=2:d=1','-c:v','ffv1',str(movie)],check=True)
            cmd=[sys.executable,str(ROOT/'scripts/score_subtitle_candidates.py'),str(movie)]
            p=subprocess.run(cmd+[str(ROOT/'fixtures/timing.srt')],capture_output=True,text=True,check=True);self.assertIn('INSIDE',p.stdout)
            self.assertNotEqual(subprocess.run(cmd+[d],capture_output=True).returncode,0)
