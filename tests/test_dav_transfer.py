"""Loopback only. Installing WsgiDAV enables the optional real-server test."""
import base64
from contextlib import contextmanager
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import importlib.util
import io
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
from wsgiref.simple_server import make_server, WSGIRequestHandler

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts' / 'dav_transfer.py'
spec = importlib.util.spec_from_file_location('dav_transfer', SCRIPT)
assert spec is not None and spec.loader is not None
dav = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dav)


@contextmanager
def serving(server):
    with server:
        th = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.02})
        th.start()
        try:
            yield f'http://127.0.0.1:{server.server_port}'
        finally:
            server.shutdown()
            th.join()


@contextmanager
def fixture(reply):
    class Handler(BaseHTTPRequestHandler):
        def handle_request(self):
            self.rfile.read(int(self.headers.get('Content-Length', '0')))
            code, headers, body = reply(self)
            self.send_response(code)
            for key, value in headers.items():
                self.send_header(key, value)
            self.end_headers()
            self.wfile.write(body)

        do_GET = do_PROPFIND = handle_request

        def log_message(self, format, *args):
            pass

    with serving(HTTPServer(('127.0.0.1', 0), Handler)) as origin:
        yield origin


def entry(href, props, status='200 OK'):
    return f'<response><href>{href}</href><propstat><prop>{props}</prop><status>HTTP/1.1 {status}</status></propstat></response>'


def multi(*rows):
    return 207, {}, ('<multistatus xmlns="DAV:">' + ''.join(rows) + '</multistatus>').encode()


DIR = '<resourcetype><collection/></resourcetype>'
FILE = '<resourcetype/><getcontentlength>3</getcontentlength>'


class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dest = Path(self.tmp.name) / 'new'
        self.secret = secrets.token_urlsafe(18)

    def cli(self, origin, *args, success=True):
        r = subprocess.run([sys.executable, '-B', str(SCRIPT), *map(str, args)],
                           env={**os.environ, 'DAV_BASE': origin + '/dav/', 'DAV_USER': 'reader',
                                'DAV_PASSWORD': self.secret}, capture_output=True, text=True, timeout=10)
        self.assertNotIn(self.secret, r.stdout + r.stderr)
        self.assertEqual(r.returncode == 0, success, r.stderr)
        return r

    def test_get_validated_and_exclusive(self):
        seen = []
        def reply(req):
            seen.append((req.command, req.path, req.headers.get('Depth'), req.headers.get('Authorization')))
            return multi(entry('/dav/a%20b', FILE)) if req.command == 'PROPFIND' else (200, {}, b'abc')
        with fixture(reply) as origin:
            r = self.cli(origin, 'get', 'a b', self.dest)
            self.assertEqual(json.loads(r.stdout)['sha256'], hashlib.sha256(b'abc').hexdigest())
            self.cli(origin, 'get', 'a b', self.dest, success=False)
        self.assertEqual(self.dest.read_bytes(), b'abc')
        self.assertEqual([s[:3] for s in seen], [('PROPFIND', '/dav/a%20b', '0'), ('GET', '/dav/a%20b', None), ('PROPFIND', '/dav/a%20b', '0')])
        self.assertTrue(all(s[3] == 'Basic ' + base64.b64encode(('reader:' + self.secret).encode()).decode() for s in seen))

    def test_failed_downloads_leave_nothing(self):
        for reply in [(200, {}, b'ab'), (200, {}, b'abcd'), (200, {'Content-Length': '9'}, b''), (206, {}, b'abc'), (403, {}, b'')]:
            with self.subTest(reply=reply), fixture(lambda r: multi(entry('/dav/a', FILE)) if r.command == 'PROPFIND' else reply) as origin:
                self.cli(origin, 'get', 'a', self.dest, success=False)
                self.assertEqual(list(self.dest.parent.iterdir()), [])

    def test_reject_foreign_traversal_failed_and_duplicate_entries(self):
        for row in [entry('https://other.invalid/dav/a', FILE), entry('/dav/%2e%2e', FILE),
                    entry('/dav/a%2Fb', FILE), entry('/dav/a', FILE, '403 Forbidden'),
                    entry('/dav/a', FILE) * 2, entry('/dav-other/a', FILE)]:
            with self.subTest(row=row), fixture(lambda _: multi(entry('/dav/', DIR), row)) as origin:
                self.cli(origin, 'list', success=False)

    def test_redirect_never_contacts_second_origin(self):
        hits = []
        def sink(req):
            hits.append(req.command)
            return 200, {}, b''
        with fixture(sink) as target:
            redirect = 302, {'Location': target + '/object?signature=redactme'}, b''
            for command in ['list', 'get']:
                with fixture(lambda r: multi(entry('/dav/a', FILE)) if command == 'get' and r.command == 'PROPFIND' else redirect) as origin:
                    args = ['list'] if command == 'list' else ['get', 'a', self.dest]
                    r = self.cli(origin, *args, success=False)
                    self.assertIn('redirect refused', r.stderr)
                    self.assertNotIn('redactme', r.stderr)
        self.assertFalse(hits)
        self.assertFalse(self.dest.exists())

    def test_unknown_size_requires_get_length(self):
        unknown = '<resourcetype/>'
        for headers, success in [({}, False), ({'Content-Length': '3'}, True)]:
            with fixture(lambda r: multi(entry('/dav/x', unknown)) if r.command == 'PROPFIND' else (200, headers, b'abc')) as origin:
                self.cli(origin, 'get', 'x', self.dest, success=success)
                self.assertEqual(self.dest.exists(), success)

    def test_no_plaintext_network_credentials(self):
        for base in ['http://nas.invalid/dav/', 'https://user:secret@example.invalid/dav/', 'https://example.invalid/dav/?token=x']:
            with self.assertRaises(dav.Error):
                dav.Client(base, 'u', self.secret)

    def test_readback_and_publish_race(self):
        with fixture(lambda _: (200, {}, b'abc')) as origin:
            client = dav.Client(origin, 'u', self.secret)
            with patch.object(Path, 'open', return_value=io.BytesIO(b'xyz')), self.assertRaisesRegex(dav.Error, 'readback'):
                dav.download(client, ('file',), 3, self.dest)
            self.assertFalse(list(self.dest.parent.iterdir()))
            link = os.link
            def race(src, dst):
                dst.write_bytes(b'other writer')
                link(src, dst)
            with patch.object(os, 'link', race), self.assertRaises(FileExistsError):
                dav.download(client, ('file',), 3, self.dest)
            self.assertEqual(list(self.dest.parent.iterdir()), [self.dest])
            self.assertEqual(self.dest.read_bytes(), b'other writer')

    def test_partial_tree_never_reports_complete(self):
        def reply(r):
            if r.command == 'PROPFIND':
                return multi(entry('/dav/', DIR), entry('/dav/a', FILE), entry('/dav/b', FILE))
            return 200, {}, b'abc' if r.path.endswith('a') else b'b'
        with fixture(reply) as origin:
            r = self.cli(origin, 'tree', '/', self.dest, success=False)
            self.assertNotIn('complete', r.stdout)
            self.assertEqual([p.name for p in self.dest.iterdir()], ['a'])
            self.cli(origin, 'tree', '/', self.dest, success=False)

    @unittest.skipUnless(importlib.util.find_spec('wsgidav'), 'optional: install WsgiDAV')
    def test_real_wsgidav(self):
        FilesystemProvider = importlib.import_module('wsgidav.fs_dav_provider').FilesystemProvider
        WsgiDAVApp = importlib.import_module('wsgidav.wsgidav_app').WsgiDAVApp
        source = self.dest.parent / 'source'
        folder = source / 'nested'
        folder.mkdir(parents=True)
        (folder / 'empty').mkdir()
        (folder / 'zero').touch()
        name = '样例 #100%.txt'
        data = b'local fixture\n' * 100000
        (folder / name).write_bytes(data)
        app = WsgiDAVApp({'provider_mapping': {'/dav': FilesystemProvider(str(source), readonly=True)},
                          'simple_dc': {'user_mapping': {'*': {'reader': {'password': self.secret}}}},
                          'http_authenticator': {'accept_basic': True, 'default_to_digest': False},
                          'verbose': 0, 'logging': {'enable': False}})
        class Quiet(WSGIRequestHandler):
            def log_message(self, format, *args):
                pass
        with serving(make_server('127.0.0.1', 0, app, handler_class=Quiet)) as origin:
            r = self.cli(origin, 'list', '/', '--recursive')
            self.assertEqual({json.loads(line)['path'] for line in r.stdout.splitlines()},
                             {'/nested', '/nested/empty', '/nested/zero', '/nested/' + name})
            r = self.cli(origin, 'tree', 'nested', self.dest)
            self.assertEqual(json.loads(r.stdout.splitlines()[-1]), {'complete': True, 'files': 2, 'bytes': len(data)})
            self.assertEqual((self.dest / name).read_bytes(), data)
            self.assertEqual((self.dest / 'zero').read_bytes(), b'')
            self.assertTrue((self.dest / 'empty').is_dir())
            self.secret = secrets.token_urlsafe(18)
            self.assertIn('401', self.cli(origin, 'list', success=False).stderr)


if __name__ == '__main__':
    unittest.main()
