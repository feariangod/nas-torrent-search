"""qBittorrent WebUI v2: inspect v1 metainfo, authenticate, add and verify by hash."""
import argparse
import hashlib
import json
import os
import re
import secrets
import sys
import time
from http.cookiejar import CookieJar
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import HTTPCookieProcessor, Request

if __package__:
    from .source_search import Problem, direct_opener, endpoint, limited, request
else:
    from source_search import Problem, direct_opener, endpoint, limited, request


def info_hash(raw):
    """Scan bounded bencode; hash original info bytes, never a reconstructed dict."""
    invalid = Problem('需要规范编码的 v1 .torrent 元数据（不支持纯 v2）')
    digest = None
    v1 = False
    count = 0

    def string(i):
        j = raw.find(b':', i, i + 10)
        if j < 0 or not re.fullmatch(rb'0|[1-9][0-9]*', raw[i:j]):
            raise invalid
        end = j + 1 + int(raw[i:j])
        if end > len(raw):
            raise invalid
        return j + 1, end

    def skip(i, depth, info=False):
        nonlocal digest, v1, count
        count += 1
        if depth > 40 or count > 200000:
            raise invalid
        c = raw[i:i+1]
        if c == b'i':
            j = raw.find(b'e', i + 1, i + 24)
            if j < 0 or not re.fullmatch(rb'0|-?[1-9][0-9]*', raw[i+1:j]):
                raise invalid
            return j + 1
        if c not in (b'l', b'd'):
            return string(i)[1]
        i += 1
        prev = None
        while raw[i:i+1] != b'e':
            key = None
            if c == b'd':
                start, i = string(i)
                key = raw[start:i]
                if prev is not None and key <= prev:
                    raise invalid
                prev = key
            is_info = depth == 0 and key == b'info'
            if info and key == b'pieces':
                start, end = string(i)
                v1 = end > start and (end - start) % 20 == 0
            end = skip(i, depth + 1, is_info)
            if is_info and raw[i:i+1] == b'd':
                digest = hashlib.sha1(raw[i:end]).hexdigest()
            i = end
        return i + 1

    if raw[:1] != b'd' or skip(0, 0) != len(raw) or not digest or not v1:
        raise invalid
    return digest


def hash_arg(text):
    if not re.fullmatch('[a-fA-F0-9]{40}', text):
        raise argparse.ArgumentTypeError('需要完整的 40 位十六进制 info-hash')
    return text.lower()


class Client:
    def __init__(self, base, loopback=False):
        p = endpoint(base, loopback)
        self.root = base.rstrip('/') + '/api/v2/'
        self.origin = p.scheme + '://' + p.netloc
        self.jar = CookieJar()
        self.opener = direct_opener(HTTPCookieProcessor(self.jar))

    def api(self, path, data=None, content_type=None):
        headers = {'Origin': self.origin, 'Referer': self.origin + '/'}
        if content_type:
            headers['Content-Type'] = content_type
        return request(self.opener, Request(self.root + path, data, headers), 2 << 20)

    def login(self):
        user, password = os.getenv('NAS_QB_USERNAME'), os.getenv('NAS_QB_PASSWORD')
        if not (user and password):
            raise Problem('缺少 NAS_QB_USERNAME 或 NAS_QB_PASSWORD')
        status, body = self.api('auth/login', urlencode({'username': user, 'password': password}).encode())
        if not (status == 204 or (status == 200 and body.strip() == b'Ok.')) or not list(self.jar):
            raise Problem('登录未确认；请检查凭据，不要反复重试')
        status, body = self.api('app/version')
        if status != 200 or not re.fullmatch(rb'v?[45]\.\d+\.\d+[a-zA-Z0-9.+~-]*', body.strip()):
            raise Problem('未能验证 qBittorrent 4/5 WebUI 会话')
        return body.strip().decode('ascii')

    def status(self, digest):
        code, body = self.api('torrents/info?' + urlencode({'hashes': digest}))
        rows = json.loads(body)
        if code != 200 or not isinstance(rows, list):
            raise Problem('状态响应无效')
        if not rows:
            return None
        if len(rows) != 1 or rows[0].get('hash', '').lower() != digest:
            raise Problem('客户端返回的任务与请求的哈希不一致')
        row = rows[0]
        if not isinstance(row.get('state'), str) or not isinstance(row.get('progress'), (int, float)):
            raise Problem('状态缺少 state 或 progress')
        return {k: row[k] for k in ('hash', 'state', 'progress', 'name', 'total_size', 'downloaded', 'num_seeds', 'num_leechs') if k in row}

    def add(self, raw, digest, version, start):
        existing = self.status(digest)
        if existing:
            return {'result': 'already_present_unchanged', 'torrent': existing}
        boundary = secrets.token_hex(24)
        field = 'stopped' if version.lstrip('v').startswith('5.') else 'paused'
        body = (f'--{boundary}\r\nContent-Disposition: form-data; name="{field}"\r\n\r\n'
                f'{"false" if start else "true"}\r\n--{boundary}\r\n'
                'Content-Disposition: form-data; name="torrents"; filename="authorized.torrent"\r\n'
                'Content-Type: application/x-bittorrent\r\n\r\n').encode() + raw + f'\r\n--{boundary}--\r\n'.encode()
        code, reply = self.api('torrents/add', body, 'multipart/form-data; boundary=' + boundary)
        if code not in (200, 204) or reply.strip().lower().startswith(b'fail'):
            raise Problem('添加请求被拒绝')
        for attempt in range(10):
            if attempt:
                time.sleep(0.5)
            row = self.status(digest)
            if row and (start or row['state'] in ('pausedUP', 'pausedDL', 'stoppedUP', 'stoppedDL')):
                return {'result': 'present_after_add', 'torrent': row}
        raise Problem('已发送请求，但目标哈希或停止状态未确认；请用 status 复查，不要盲目重试')


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--allow-loopback-http', action='store_true')
    sub = ap.add_subparsers(dest='cmd', required=True)
    sub.add_parser('check')
    sub.add_parser('status').add_argument('hash', type=hash_arg)
    add = sub.add_parser('add', allow_abbrev=False)
    add.add_argument('torrent', type=Path)
    add.add_argument('--expect', type=hash_arg)
    add.add_argument('--apply', action='store_true', help='upload this torrent; defaults to stopped')
    add.add_argument('--start', action='store_true', help='allow transfer on add (requires --apply)')
    a = ap.parse_args(argv)
    try:
        if a.cmd == 'add':
            with a.torrent.open('rb') as f:
                raw = limited(f, 16 << 20)
            digest = info_hash(raw)
            if a.expect and digest != a.expect:
                raise Problem('本地种子与 --expect 不符，未发送')
            if (a.apply and not a.expect) or (a.start and not a.apply):
                raise Problem('写入需要 --apply 和 --expect；启动还需 --start')
            if not a.apply:
                print(json.dumps({'result': 'offline_preview', 'hash': digest}))
                return 0
            client = Client(os.getenv('NAS_QB_URL', ''), a.allow_loopback_http)
            result = client.add(raw, digest, client.login(), a.start)
        else:
            client = Client(os.getenv('NAS_QB_URL', ''), a.allow_loopback_http)
            version = client.login()
            if a.cmd == 'check':
                result = {'result': 'authenticated', 'version': version}
            else:
                result = client.status(a.hash)
                if not result:
                    print(json.dumps({'result': 'not_found', 'hash': a.hash}))
                    return 1
        print(json.dumps(result, ensure_ascii=True))
        return 0
    except Problem as exc:
        print(exc, file=sys.stderr)
    except (OSError, ValueError, TypeError, AttributeError, RecursionError):
        print('文件或 API 响应无效；未核实成功', file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main())
