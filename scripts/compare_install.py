#!/usr/bin/env python3
"""Compare a POSIX skill installation against a reviewed Git commit (read only)."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import sys


def git(repo,*args):
    return subprocess.check_output(['git','-C',str(repo),*args])


def compare(repo, rev, directory):
    sha=git(repo,'rev-parse','--verify','--end-of-options',rev+'^{commit}').decode().strip()
    records={}
    for row in git(repo,'ls-tree','-rz',sha).split(b'\0'):
        if not row: continue
        head,name=row.split(b'\t',1); mode,kind,oid=head.split(); label=os.fsdecode(name)
        if kind!=b'blob' or mode not in (b'100644',b'100755'):
            raise ValueError('unsupported git entry: '+label)
        records[label]=(hashlib.sha256(git(repo,'cat-file','blob',oid.decode())).digest(),mode==b'100755')
    if directory.is_symlink() or not directory.is_dir(): raise ValueError('expected a real installed skill directory')
    seen=set(); changed=[]; extra=[]; modes=[]
    def fail(e): raise e
    for root,dirs,files in os.walk(directory,followlinks=False,onerror=fail):
        p=Path(root); dirs.sort()
        for d in list(dirs):
            name=(p/d).relative_to(directory).as_posix()
            if (p/d).is_symlink(): dirs.remove(d); files.append(d)
            elif (d=='.git' and p==directory) or d=='__pycache__': dirs.remove(d)
        for f in sorted(files):
            file=p/f; name=file.relative_to(directory).as_posix()
            if name not in records: extra.append(name); continue
            seen.add(name); st=file.lstat(); expected,executable=records[name]
            if not stat.S_ISREG(st.st_mode): changed.append(name); continue
            with file.open('rb') as h: digest=hashlib.file_digest(h,'sha256').digest()
            if digest!=expected: changed.append(name)
            if bool(st.st_mode & 0o100)!=executable: modes.append(name)
    missing=sorted(set(records)-seen)
    return {'commit':sha,'tracked_files':len(records),'missing':missing,'changed':sorted(changed),'extra':sorted(extra),'executable_bit_diff':sorted(modes),'match':not (missing or changed or extra or modes)}


def main():
    arg=argparse.ArgumentParser(description=__doc__);arg.add_argument('installed',type=Path);arg.add_argument('--repo',type=Path,default=Path(__file__).resolve().parents[1]);arg.add_argument('--ref',default='HEAD');a=arg.parse_args()
    try: result=compare(a.repo,a.ref,a.installed)
    except (OSError,subprocess.SubprocessError,ValueError) as e: arg.exit(2,str(e)+'\n')
    print(json.dumps(result,ensure_ascii=False,indent=2));return 0 if result['match'] else 1


if __name__=='__main__': sys.exit(main())
