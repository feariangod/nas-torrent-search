#!/usr/bin/env python3
"""Offline sample: inspect v1, check payload, stage, read back, and detect duplicates."""
import hashlib
from pathlib import Path
import tempfile
import subprocess
import sys
from library_file import land

ROOT = Path(__file__).resolve().parents[1]
SAMPLE_HASH = '99d459c13136aaa51e1a8f4768fd77b48c14ab92'
SAMPLE_SHA256 = '1fc9ca4d1d95d7b96e5691931c109179b648f43a73fabf9eaa3b83974cc3075a'


def main():
    for val, rc in [(SAMPLE_HASH,0),('0'*40,2)]:
        p = subprocess.run([sys.executable, str(ROOT/'scripts/torrent_verify_local.py'),str(ROOT/'fixtures/sample.torrent'),'--expect',val],capture_output=True,text=True)
        if p.returncode != rc or ('MISMATCH' if rc else 'MATCH') not in p.stdout:
            raise SystemExit('torrent check failed')
    src = ROOT/'fixtures/sample.txt'
    with tempfile.TemporaryDirectory(prefix='nas-skill-demo-') as d:
        lib = Path(d).resolve()
        states = [land(src,lib,SAMPLE_SHA256,commit) for commit in [False,True,True]]
        if states != ['planned','landed_verified','already_verified'] or hashlib.sha256((lib/src.name).read_bytes()).hexdigest()!=SAMPLE_SHA256:
            raise SystemExit('library test failed')
        print('种子正反例：MATCH / MISMATCH；样件：', src.stat().st_size, 'bytes；落盘：', ' → '.join(states))
        print('离线演练通过；未测试联网、网盘、P2P 或播放器。临时目录自动清理。')


if __name__=='__main__':
    main()
