"""Small ViralTok API adapter. Only GETs may be retried. Never log response bodies or URLs."""
import json
import mimetypes
import os
import shutil
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

API = 'https://api.viraltok.ai/api/v1'


def key():
    token = os.getenv('VIRALTOK_API_KEY', '').strip()
    if token:
        return token
    p = Path(os.getenv('CODEX_HOME', Path.home() / '.codex')) / 'secrets' / 'drama-commerce.env'
    if p.is_file():
        for row in p.read_text(encoding='utf-8').splitlines():
            name, sep, value = row.partition('=')
            if sep and name.strip() == 'VIRALTOK_API_KEY' and value.strip():
                return value.strip().strip("\"'")
    raise ValueError("未配置 VIRALTOK_API_KEY")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise ValueError("渠道返回了重定向，请核查接口地址")


def url(value):
    parsed = urllib.parse.urlsplit(value)
    if parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError('渠道未返回有效的 HTTPS 媒体链接')
    return value


class Client:
    def __init__(self):
        try:
            import certifi
            context = ssl.create_default_context(cafile=certifi.where())
        except ImportError:
            context = ssl.create_default_context()
        self.opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=context), NoRedirect())

    def call(self, endpoint, body=None, mime='application/json'):
        headers = {'Accept': 'application/json', 'User-Agent': 'shop-video-remake/1.0'}
        if endpoint != '/models':
            token = key()
            if not token.isascii() or not token.isprintable():
                raise ValueError('凭据格式无效')
            headers['Authorization'] = 'Bearer ' + token
        if body is not None:
            headers['Content-Type'] = mime
        request = urllib.request.Request(API + endpoint, data=body, headers=headers)
        for attempt in range(3):
            try:
                with self.opener.open(request, timeout=180) as response:
                    result = json.loads(response.read(16 << 20))
                break
            except OSError as exc:
                status = getattr(exc, 'code', None)
                if body is not None or attempt == 2 or (status and status < 500 and status != 429):
                    raise ValueError(f'ViralTok 网络请求未成功，HTTP {status or "未知"}') from None
                time.sleep(2 ** attempt)
        code = str(result.get('code', '0'))
        if code not in ('0', '200', '20000'):
            raise ValueError('ViralTok 业务错误 ' + (code if code.isdigit() else '请查控制台'))
        return result['data']

    def catalog(self):
        return self.call('/models')['list']

    def balance(self):
        return self.call('/user/balance')['available']

    def upload(self, path):
        boundary = uuid.uuid4().hex
        kind = mimetypes.guess_type(path.name)[0] or 'application/octet-stream'
        header = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="asset{path.suffix}"'
                  f'\r\nContent-Type: {kind}\r\n\r\n').encode()
        body = header + path.read_bytes() + f'\r\n--{boundary}--\r\n'.encode()
        data = self.call('/files/upload', body, f'multipart/form-data; boundary={boundary}')
        return url(data['url'])

    def create(self, params):
        return self.call('/videos', json.dumps(params, ensure_ascii=False).encode())

    def query(self, task_id):
        return self.call('/videos/' + urllib.parse.quote(task_id, safe=''))

    def download(self, media, target):
        # Do not forward the authenticated API request to a storage host.
        tmp = target.with_suffix('.mp4.part')
        with self.opener.open(url(media), timeout=300) as stream, tmp.open('wb') as out:
            shutil.copyfileobj(stream, out)
        if tmp.stat().st_size < 100 or target.exists():
            raise ValueError('成片下载异常或目标已存在')
        tmp.replace(target)
