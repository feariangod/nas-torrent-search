#!/usr/bin/env python3
"""Read-only DAV client: enumerate, fetch one file, or copy a fresh tree."""
import argparse
import base64
from contextlib import contextmanager
import getpass
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import sys
import tempfile
from urllib.parse import quote, unquote, urlsplit
import xml.etree.ElementTree as ET


D = '{DAV:}'
PROPS = b'<propfind xmlns="DAV:"><prop><resourcetype/><getcontentlength/></prop></propfind>'
BLOCK = 1024 * 1024
MAX_XML = 16 * BLOCK


class Error(ValueError):
    pass


def segments(path):
    """Validate a decoded relative path; never interpret a name as a URL."""
    parts = path.strip('/').split('/') if path.strip('/') else []
    for s in parts:
        if (s in ('', '.', '..') or '\\' in s or ':' in s or
                any(ord(c) < 32 or ord(c) == 127 for c in s)):
            raise Error('unsafe path component')
    return tuple(parts)


def url_parts(path):
    if re.search(r'%(?![0-9a-fA-F]{2})|%2f', path, re.I) or '//' in path:
        raise Error('invalid DAV path encoding')
    return segments(unquote(path, errors='strict'))


def ok(status):
    return re.fullmatch(r'HTTP/\d(?:\.\d)? 2\d\d(?: .*)?', status or '')


class Client:
    def __init__(self, base, user, password):
        u = urlsplit(base)
        if (u.scheme not in ('http', 'https') or not u.hostname or u.username is not None
                or u.query or u.fragment or '\\' in u.netloc or ':' in user or not user or not password):
            raise Error('expected clean HTTP(S) DAV base URL and nonempty credentials')
        if u.scheme == 'http' and u.hostname not in ('127.0.0.1', '::1'):
            raise Error('HTTP allowed only at numeric loopback; use verified HTTPS or SSH forwarding')
        self.host = u.hostname
        self.base = u
        self.root = url_parts(u.path)
        self.auth = 'Basic ' + base64.b64encode(f'{user}:{password}'.encode()).decode()

    @contextmanager
    def request(self, method, parts, directory=False, depth=None):
        # Direct connection only: no proxy environment, cookie jar or redirect handler.
        conn_type = http.client.HTTPSConnection if self.base.scheme == 'https' else http.client.HTTPConnection
        conn = conn_type(self.host, self.base.port, timeout=60)
        path = '/' + '/'.join(quote(s, safe='') for s in self.root + parts)
        headers = {'Authorization': self.auth, 'Accept-Encoding': 'identity'}
        body = None
        if depth is not None:
            headers.update({'Depth': str(depth), 'Content-Type': 'application/xml; charset=utf-8'})
            body = PROPS
        try:
            conn.request(method, path.rstrip('/') + '/' if directory else path, body, headers)
            with conn.getresponse() as resp:
                if 300 <= resp.status < 400:
                    raise Error(f'HTTP {resp.status}: redirect refused; use DAV local proxy policy')
                if resp.status != (207 if depth is not None else 200):
                    raise Error(f'{method} HTTP {resp.status}')
                if resp.getheader('Content-Encoding', 'identity').lower() != 'identity':
                    raise Error('unexpected content encoding')
                yield resp
        finally:
            conn.close()

    def properties(self, parts, listing):
        with self.request('PROPFIND', parts, directory=listing, depth=int(listing)) as resp:
            data = resp.read(MAX_XML + 1)
        if len(data) > MAX_XML or b'<!DOCTYPE' in data or b'\x00' in data:
            raise Error('oversized or unsupported XML')
        xml = ET.fromstring(data.decode('utf-8-sig'))
        if xml.tag != D + 'multistatus':
            raise Error('expected DAV multistatus')
        items = {}
        prefix = self.root + parts
        for item in xml.findall(D + 'response'):
            href = item.findtext(D + 'href', '')
            u = urlsplit(href)
            if (u.query or u.fragment or not u.path.startswith('/') or href.startswith('//') or
                    ((u.scheme or u.netloc) and (u.scheme, u.netloc.lower()) !=
                     (self.base.scheme, self.base.netloc.lower()))):
                raise Error('unexpected DAV href origin or format')
            key = url_parts(u.path)
            if key in items or not (key == prefix or (listing and key[:-1] == prefix)):
                raise Error('duplicate or out-of-scope DAV response')
            if item.find(D + 'status') is not None and not ok(item.findtext(D + 'status')):
                raise Error('DAV resource failed inside multistatus')
            props = {}
            for ps in item.findall(D + 'propstat'):
                if ok(ps.findtext(D + 'status')):
                    props.update((p.tag, p) for p in ps.findall(D + 'prop/*'))
            if D + 'resourcetype' not in props:
                raise Error('DAV resource type unavailable')
            folder = props[D + 'resourcetype'].find(D + 'collection') is not None
            length = props.get(D + 'getcontentlength')
            size = None if length is None or folder else length.text
            if size is not None and not re.fullmatch('[0-9]+', size):
                raise Error('invalid DAV size')
            items[key] = (folder, int(size) if size is not None else None)
        if prefix not in items or (listing and not items[prefix][0]):
            raise Error('missing target or not a collection')
        if not listing:
            return items[prefix]
        del items[prefix]
        return [(k[-1], *v) for k, v in sorted(items.items())]

    def walk(self, root, recursive):
        pending = [root]
        while pending:
            parent = pending.pop()
            children = self.properties(parent, True)
            dirs = []
            for name, folder, size in children:
                parts = parent + (name,)
                yield parts, folder, size
                if folder and recursive:
                    if len(parts) - len(root) > 64:
                        raise Error('directory nesting exceeds limit')
                    dirs.append(parts)
            pending.extend(reversed(dirs))


def download(client, parts, size, dest):
    if os.path.lexists(dest):
        raise Error('destination exists; not overwritten')
    with client.request('GET', parts) as resp:
        length = resp.getheader('Content-Length')
        if length is not None:
            if not re.fullmatch('[0-9]+', length) or size not in (None, int(length)):
                raise Error('DAV/GET length mismatch')
            size = int(length)
        if size is None:
            raise Error('no expected length from DAV or GET')
        digest = hashlib.sha256()
        count = 0
        tmp = tempfile.NamedTemporaryFile(dir=dest.parent, prefix='.dav-', suffix='.part', delete=False)
        stage = Path(tmp.name)
        try:
            with tmp as out:
                while True:
                    block = resp.read(BLOCK)
                    if not block:
                        break
                    count += len(block)
                    if count > size:
                        raise Error('excess download bytes')
                    out.write(block)
                    digest.update(block)
                if count != size:
                    raise Error('short download')
                out.flush()
                os.fsync(out.fileno())
            check = hashlib.sha256()
            with stage.open('rb') as src:
                for block in iter(lambda: src.read(BLOCK), b''):
                    check.update(block)
            if check.digest() != digest.digest() or stage.stat().st_size != size:
                raise Error('local readback mismatch')
            os.link(stage, dest)  # Atomic no-replace, including concurrent publishers.
        finally:
            stage.unlink()
    return {'path': str(dest), 'bytes': count, 'sha256': digest.hexdigest()}


def emit(row):
    print(json.dumps(row, ensure_ascii=True), flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--base', default=os.getenv('DAV_BASE'), help='DAV root URL (or DAV_BASE)')
    p.add_argument('--user', default=os.getenv('DAV_USER'), help='DAV username (or DAV_USER)')
    sub = p.add_subparsers(dest='cmd', required=True)
    ls = sub.add_parser('list', help='list immediate children as JSON lines')
    ls.add_argument('remote', nargs='?', default='/')
    ls.add_argument('--recursive', action='store_true')
    for cmd, desc in [('get', 'download one file'), ('tree', 'copy collection to a NEW directory')]:
        s = sub.add_parser(cmd, help=desc)
        s.add_argument('remote')
        s.add_argument('destination', type=Path)
    a = p.parse_args()
    if not a.base or not a.user:
        p.error('set --base and --user (or DAV_BASE and DAV_USER)')
    password = os.getenv('DAV_PASSWORD')
    if password is None:
        if not sys.stdin.isatty():
            p.error('use a terminal prompt or supply DAV_PASSWORD from a secret store')
        password = getpass.getpass('DAV password: ')
    client = Client(a.base, a.user, password)
    root = segments(a.remote)
    if a.cmd == 'get':
        folder, size = client.properties(root, False)
        if folder:
            raise Error('collection: use tree, not get')
        emit(download(client, root, size, a.destination))
    elif a.cmd == 'list':
        for path, folder, size in client.walk(root, a.recursive):
            emit({'path': '/' + '/'.join(path), 'type': 'directory' if folder else 'file', 'bytes': size})
    else:
        # Exclusive, private new root; do not merge into pre-existing trees/symlinks.
        a.destination.mkdir(mode=0o700)
        files = total = 0
        for path, folder, size in client.walk(root, True):
            dest = a.destination.joinpath(*path[len(root):])
            if folder:
                dest.mkdir(mode=0o700)
            else:
                row = download(client, path, size, dest)
                emit(row)
                files += 1
                total += row['bytes']
        emit({'complete': True, 'files': files, 'bytes': total})


if __name__ == '__main__':
    try:
        main()
    except Error as exc:
        sys.exit('dav: ' + str(exc))
    except (OSError, ValueError, http.client.HTTPException, ET.ParseError, EOFError) as exc:
        # Do not echo server-controlled headers, XML, filenames or signed URLs.
        sys.exit(f'dav: {type(exc).__name__}; check network, DAV response and destination filesystem')
