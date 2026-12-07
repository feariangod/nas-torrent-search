"""Offline tests: ephemeral loopback HTTP only; no installed daemon or NAS credentials."""
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import secrets
import sys
from typing import cast
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest.mock import patch
from urllib.parse import parse_qs

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts import qb_client as qb, source_search as src

INFO = b'd6:lengthi1e4:name1:x12:piece lengthi16384e6:pieces20:' + hashlib.sha1(b'x').digest() + b'e'
RAW = b'd4:info' + INFO + b'e'
DIGEST = hashlib.sha1(INFO).hexdigest()


class Server(HTTPServer):
    paths: list
    rows: list
    uploads: list
    drop: bool
    login_code: int
    version: str
    state: str
    password: str
    cookie: str


class Stub(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def reply(self, status, body=b'', **headers):
        self.send_response(status)
        for k, v in headers.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        s = cast(Server, self.server)
        s.paths.append(self.path)
        if self.path == '/index/':
            assert not self.headers.get('Cookie') and not self.headers.get('Authorization')
            return self.reply(200, b'<a href="Release-A.TORRENT">File</a><a href="Release-A.TORRENT">dup</a>'
                              b'<a href="https://other.example/a.torrent">external</a><a href="iso.iso">ISO</a>')
        if self.path == '/redirect':
            return self.reply(302, Location='/index/')
        if self.headers.get('Cookie') != s.cookie:
            return self.reply(403)
        if self.path.endswith('/app/version'):
            return self.reply(200, s.version.encode())
        if self.path == '/api/v2/torrents/info?hashes=' + DIGEST:
            return self.reply(200, json.dumps(s.rows).encode())
        self.reply(404)

    def do_POST(self):
        s = cast(Server, self.server)
        s.paths.append(self.path)
        body = self.rfile.read(int(self.headers['Content-Length']))
        if self.headers.get('Origin') != 'http://' + self.headers['Host']:
            return self.reply(403)
        if self.path == '/api/v2/auth/login':
            if parse_qs(body.decode()) != {'username': ['fixture'], 'password': [s.password]}:
                return self.reply(200, b'Fails.')
            cookies = {'Set-Cookie': s.cookie + '; Path=/; HttpOnly'} if s.cookie else {}
            return self.reply(s.login_code, b'Ok.' if s.login_code == 200 else b'', **cookies)
        if self.path == '/api/v2/torrents/add' and self.headers.get('Cookie') == s.cookie:
            s.uploads.append(body)
            if not s.drop:
                s.rows = [{'hash': DIGEST, 'progress': 0, 'state': s.state}]
            return self.reply(200, b'Ok.')
        self.reply(403)


class SourcesTest(unittest.TestCase):
    def setUp(self):
        s = self.s = Server(('127.0.0.1', 0), Stub)
        self.addCleanup(s.server_close)
        t = threading.Thread(target=s.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True)
        t.start()
        self.addCleanup(t.join)
        self.addCleanup(s.shutdown)
        self.base = 'http://127.0.0.1:%d' % s.server_port
        s.paths, s.rows, s.uploads = [], [], []
        s.drop, s.login_code, s.version, s.state = False, 204, 'v5.2.0', 'stoppedDL'
        s.cookie = 'arbitrary_session_name=' + secrets.token_hex(12)
        s.password = secrets.token_hex(12)
        self.addCleanup(self.enter_env(s).stop)
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.tmp = Path(d.name)
        self.file = self.tmp / 'test.torrent'
        self.file.write_bytes(RAW)

    def enter_env(self, s):
        ctx = patch.dict(os.environ, {'NAS_QB_URL': self.base, 'NAS_QB_USERNAME': 'fixture', 'NAS_QB_PASSWORD': s.password}, clear=True)
        ctx.start()
        return ctx

    def cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = qb.main(['--allow-loopback-http', *map(str, args)])
        self.assertNotIn(self.s.password, out.getvalue() + err.getvalue())
        if self.s.cookie:
            self.assertNotIn(self.s.cookie, out.getvalue() + err.getvalue())
        return rc, json.loads(out.getvalue()) if out.getvalue() else {}

    def test_local_catalog_without_network(self):
        rows = src.search(ROOT / 'examples/sources.example.json', 'local', 'AMD64 server')
        self.assertEqual(len(rows), 1)
        self.assertEqual(src.search(ROOT / 'examples/sources.example.json', 'local', 'missing'), [])
        self.assertEqual(self.s.paths, [])

    def test_live_html_search_and_source_boundary(self):
        cfg = self.tmp / 'config.json'
        spec = {'type': 'html', 'authorized': False, 'url': self.base + '/index/'}
        def save():
            cfg.write_text(json.dumps({'sources': {'test': spec}}))
        save()
        with self.assertRaises(src.Problem):
            src.search(cfg, 'test', 'release', True)
        spec['authorized'] = True
        save()
        with self.assertRaises(src.Problem):
            src.search(cfg, 'test', 'release')
        self.assertEqual(self.s.paths, [])
        self.assertEqual([r['torrent_url'] for r in src.search(cfg, 'test', 'release', True)], [self.base + '/index/Release-A.TORRENT'])
        spec['url'] = self.base + '/redirect'
        save()
        with self.assertRaises(src.Problem):
            src.search(cfg, 'test', 'release', True)
        self.assertEqual(self.s.paths, ['/index/', '/redirect'])

    def test_endpoint_policy(self):
        for url in ['http://localhost', 'http://127.0.0.1.example', 'http://192.0.2.1', 'http://[::]', 'https://name@example.org', 'https://example.org/?key=x', 'file:///tmp/a', 'http://127.0.0.1:99999']:
            with self.subTest(url=url), self.assertRaises(src.Problem):
                src.endpoint(url, True)
        src.endpoint('http://[::1]:8080', True)
        src.endpoint('https://example.org/qb')
        with self.assertRaises(src.Problem):
            src.endpoint(self.base)

    def test_preview_and_opt_in(self):
        self.assertEqual(self.cli('add', self.file), (0, {'result': 'offline_preview', 'hash': DIGEST}))
        for args in [('--start',), ('--apply',), ('--apply', '--expect', '0'*40)]:
            self.assertEqual(self.cli('add', self.file, *args)[0], 2)
        self.assertEqual(self.s.paths, [])

    def test_invalid_metainfo(self):
        for blob in [b'<html>', RAW + b'e', RAW[:-1], RAW.replace(b'pieces', b'piecesX'), b'd4:infodee', b'd4:info' + b'l'*45 + b'e'*46]:
            with self.assertRaises(src.Problem):
                qb.info_hash(blob)

    def test_204_cookie_add_and_duplicate(self):
        self.assertEqual(self.cli('status', DIGEST)[0], 1)
        args = ('add', self.file, '--expect', DIGEST, '--apply')
        rc, row = self.cli(*args)
        self.assertEqual((rc, row['torrent']['hash']), (0, DIGEST))
        self.assertEqual(self.cli(*args)[1]['result'], 'already_present_unchanged')
        self.assertEqual(len(self.s.uploads), 1)
        self.assertIn(b'name="stopped"\r\n\r\ntrue\r\n', self.s.uploads[0])
        self.assertIn(RAW, self.s.uploads[0])

    def test_legacy_login_and_explicit_start(self):
        self.s.login_code, self.s.version, self.s.state = 200, 'v4.5.2', 'downloading'
        self.assertEqual(self.cli('check')[1]['version'], 'v4.5.2')
        self.assertEqual(self.cli('add', self.file, '--expect', DIGEST, '--apply', '--start')[0], 0)
        self.assertIn(b'name="paused"\r\n\r\nfalse\r\n', self.s.uploads[0])

    def test_login_failure_stops_before_add(self):
        with patch.dict(os.environ, NAS_QB_PASSWORD='wrong'):
            self.assertEqual(self.cli('add', self.file, '--expect', DIGEST, '--apply')[0], 2)
        self.assertEqual(self.s.paths, ['/api/v2/auth/login'])

    def test_success_code_without_cookie_not_authenticated(self):
        self.s.cookie = ''
        self.assertEqual(self.cli('check')[0], 2)
        self.assertEqual(self.s.paths, ['/api/v2/auth/login'])

    def test_no_false_success_when_add_accepted_but_absent(self):
        self.s.drop = True
        with patch.object(qb.time, 'sleep'):
            self.assertEqual(self.cli('add', self.file, '--expect', DIGEST, '--apply')[0], 2)
        self.assertEqual(len(self.s.uploads), 1)

    def test_unrelated_hash_not_verified(self):
        self.s.rows = [{'hash': 'a'*40, 'progress': 1, 'state': 'uploading'}]
        self.assertEqual(self.cli('status', DIGEST)[0], 2)


if __name__ == '__main__':
    unittest.main()
