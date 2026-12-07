#!/usr/bin/env python3
"""Inspect or safely land one authorized local file in a trusted POSIX library."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile


def digest(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as fp:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError('regular file required')
        h = hashlib.sha256()
        for chunk in iter(lambda: fp.read(1024 * 1024), b''):
            h.update(chunk)
        return h.hexdigest()


def land(src, folder, expected, apply=False):
    # User-owned target directory, not a shared or adversarial namespace.
    folder = Path(folder).absolute()
    if folder.resolve(strict=True) != folder or not folder.is_dir():
        raise ValueError('existing real destination directory required')
    if not re.fullmatch('[a-fA-F0-9]{64}', expected):
        raise ValueError('expected SHA-256 required')
    expected = expected.lower()
    target = folder / src.name
    if digest(src) != expected:
        raise ValueError('source digest mismatch')
    if os.path.lexists(target):
        if digest(target) != expected:
            raise ValueError('different item at destination; not overwriting')
        return 'already_verified'
    if not apply:
        return 'planned'
    with tempfile.NamedTemporaryFile(dir=folder, prefix='.nas-stage-') as stage:
        fd = os.open(src, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, 'rb') as source:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise ValueError('regular source required')
            for chunk in iter(lambda: source.read(1024 * 1024), b''):
                stage.write(chunk)
        stage.flush()
        os.fsync(stage.fileno())
        if digest(stage.name) != expected:
            raise ValueError('staged digest mismatch')
        os.link(stage.name, target)  # fails closed on collision or unsupported FS
    if digest(target) != expected:
        raise ValueError('destination read-back failed; inspect target')
    return 'landed_verified'


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('file', type=Path); p.add_argument('destination', type=Path)
    p.add_argument('--sha256', required=True); p.add_argument('--apply', action='store_true')
    args = p.parse_args()
    try:
        print(json.dumps({'state': land(args.file, args.destination, args.sha256, args.apply), 'name':args.file.name, 'sha256':args.sha256.lower()}, ensure_ascii=False))
    except (OSError, ValueError) as exc:
        p.exit(2, f'Not verified: {exc}\n')


if __name__ == '__main__':
    main()
