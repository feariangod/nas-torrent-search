"""Read one explicitly selected, authorized catalog or publisher index. Stdlib only."""
import argparse
import http.client
import ipaddress
import json
import re
import sys
from html.parser import HTMLParser
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import unquote, urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


class Problem(ValueError):
    """Safe-to-display error (never include a response body or credential)."""


def endpoint(url, loopback=False):
    if not isinstance(url, str) or re.search(r'[\x00-\x20\x7f\\?#]', url):
        raise Problem('需要不含空白、认证、查询或片段的 URL')
    try:
        p = urlsplit(url)
        host = p.hostname
        port = p.port  # validate even if not explicitly needed
        if not host or '@' in p.netloc or '%' in p.netloc or port == 0:
            raise ValueError
    except ValueError:
        raise Problem('无效的服务地址') from None
    if p.scheme == 'https':
        return p
    if p.scheme == 'http' and loopback:
        try:
            if ipaddress.ip_address(host).is_loopback:
                return p
        except ValueError:
            pass
    raise Problem('需要经验证的 HTTPS；明文仅允许显式启用的数字回环地址')


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def direct_opener(*handlers):
    return build_opener(ProxyHandler({}), NoRedirect(), *handlers)


def limited(stream, maximum):
    data = stream.read(maximum + 1)
    if len(data) > maximum:
        raise Problem('输入超出大小限制')
    return data


def request(opener, req, maximum):
    try:
        with opener.open(req, timeout=12) as r:
            return r.status, limited(r, maximum)
    except HTTPError as exc:
        exc.close()
        raise Problem('HTTP %d（不跟随跳转；请核对地址或权限）' % exc.code) from None
    except (URLError, OSError, http.client.HTTPException) as exc:
        raise Problem('连接或 TLS 校验失败：%s' % type(exc).__name__) from None


class TorrentLinks(HTMLParser):
    def __init__(self, base):
        super().__init__()
        self.base = base
        self.links = {}

    def handle_starttag(self, tag, attrs):
        href = dict(attrs).get('href')
        if tag != 'a' or not href:
            return
        try:
            url = urljoin(self.base, href)
            p = endpoint(url, loopback=True)
        except ValueError:
            return
        base = urlsplit(self.base)
        if (p.scheme, p.netloc) != (base.scheme, base.netloc) or not p.path.lower().endswith('.torrent'):
            return
        self.links[url] = unquote(p.path.rsplit('/', 1)[-1])


def search(config, source, query, loopback=False):
    with Path(config).open('rb') as f:
        sources = json.loads(limited(f, 2 << 20))['sources']
    spec = sources[source]
    if spec.get('authorized') is not True:
        raise Problem('必须先在配置中确认该来源已获授权')
    if spec['type'] == 'catalog':
        rows = spec['items']
        if not isinstance(rows, list):
            raise Problem('items 必须是数组')
    elif spec['type'] == 'html':
        url = spec['url']
        endpoint(url, loopback)
        status, raw = request(direct_opener(), Request(url, headers={'Accept': 'text/html'}), 2 << 20)
        if status != 200:
            raise Problem('索引未返回 200')
        parser = TorrentLinks(url)
        parser.feed(raw.decode('utf-8', 'replace'))
        parser.close()
        rows = [{'title': title, 'torrent_url': link} for link, title in parser.links.items()]
    else:
        raise Problem('仅支持 catalog 和 html')
    terms = query.casefold().split()
    if not terms:
        raise Problem('搜索词不能为空')
    out = []
    for row in rows:
        title, url = row['title'], row['torrent_url']
        p = endpoint(url, loopback)
        if not isinstance(title, str) or not p.path.lower().endswith('.torrent'):
            raise Problem('条目需要标题和 .torrent 地址')
        if all(word in title.casefold() for word in terms):
            out.append({'source': source, 'title': title, 'torrent_url': url})
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--config', required=True, type=Path)
    ap.add_argument('--source', required=True)
    ap.add_argument('--allow-loopback-http', action='store_true')
    ap.add_argument('query')
    a = ap.parse_args(argv)
    try:
        rows = search(a.config, a.source, a.query, a.allow_loopback_http)
        print(json.dumps(rows, ensure_ascii=True, indent=2))
        return 0 if rows else 1
    except Problem as exc:
        print(exc, file=sys.stderr)
    except (ValueError, OSError, KeyError, TypeError, AttributeError, RecursionError):
        print('不能读取配置或来源；请检查 JSON、来源名称、条目格式', file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main())
