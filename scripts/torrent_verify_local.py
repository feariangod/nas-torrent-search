"""Offline inspector for trusted, canonical v1 metainfo; no network access."""
import argparse
import datetime
import hashlib
import sys


def bdecode(data, i=0):
    """Minimal bencode decoder. Returns (value, next_index).

    NOTE the string branch advances by `j + 1 + n`, not `i + 1 + n` — getting
    that wrong desynchronises the stream and surfaces as
    `int() invalid literal ... b'e42'` several keys later.
    """
    c = data[i:i + 1]
    if c == b'i':
        j = data.index(b'e', i)
        return int(data[i + 1:j]), j + 1
    if c == b'l':
        i += 1
        out = []
        while data[i:i + 1] != b'e':
            v, i = bdecode(data, i)
            out.append(v)
        return out, i + 1
    if c == b'd':
        i += 1
        out = {}
        while data[i:i + 1] != b'e':
            k, i = bdecode(data, i)
            v, i = bdecode(data, i)
            out[k] = v
        return out, i + 1
    j = data.index(b':', i)
    n = int(data[i:j])
    return data[j + 1:j + 1 + n], j + 1 + n


def bencode(x):
    if isinstance(x, int):
        return b'i%de' % x
    if isinstance(x, bytes):
        return b'%d:%s' % (len(x), x)
    if isinstance(x, list):
        return b'l' + b''.join(bencode(i) for i in x) + b'e'
    if isinstance(x, dict):
        return b'd' + b''.join(bencode(k) + bencode(x[k]) for k in sorted(x)) + b'e'
    raise TypeError(type(x))


def pretty(b):
    return b.decode('utf-8', 'replace') if isinstance(b, bytes) else str(b)


def report(path, expect=None):
    raw = open(path, 'rb').read()
    if raw[:1] != b'd':
        print('%s: NOT a torrent (first byte %r) — 200 + HTML is not a torrent'
              % (path, raw[:1]))
        return False
    try:
        meta, _ = bdecode(raw)
        info = meta[b'info']
    except Exception as exc:                      # noqa: BLE001 - report, don't crash
        print('%s: PARSE FAILED (%s)' % (path, exc))
        return False

    digest = hashlib.sha1(bencode(info)).hexdigest()
    files = info.get(b'files')
    if files:
        total = sum(f[b'length'] for f in files)
    else:
        total = info[b'length']

    print('=' * 78)
    print('file      :', path)
    print('name      :', pretty(info[b'name']))
    print('total     : %.2f GiB (%.2f GB)' % (total / 2 ** 30, total / 1e9))
    print('bytes     :', total)
    print('files     :', len(files) if files else 1)
    print('info_hash :', digest.upper())
    if b'creation date' in meta:
        print('created   :', datetime.datetime.fromtimestamp(meta[b'creation date']))
    if b'created by' in meta:
        print('created by:', pretty(meta[b'created by']))
    if b'comment' in meta:
        print('comment   :', pretty(meta[b'comment'])[:160])
    print('trackers  :', len(meta.get(b'announce-list') or []) or
          (1 if b'announce' in meta else 0))

    if files:
        for f in sorted(files, key=lambda y: -y[b'length'])[:10]:
            print('   %8.2f GiB  %s'
                  % (f[b'length'] / 2 ** 30, pretty(b'/'.join(f[b'path']))[:110]))
    else:
        print('   single file (see name)')

    if expect:
        ok = digest.upper() == expect.upper()
        print('expect    :', 'MATCH' if ok else 'MISMATCH — do NOT deliver this hash')
        return ok
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('torrents', nargs='+')
    ap.add_argument('--expect', help='40-hex info hash the index claimed')
    args = ap.parse_args()
    ok = True
    for path in args.torrents:
        ok = report(path, args.expect) and ok
    return 0 if ok else 2


if __name__ == '__main__':
    sys.exit(main())
