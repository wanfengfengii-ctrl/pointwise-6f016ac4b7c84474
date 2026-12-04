import json
from http.client import HTTPConnection
from urllib.parse import urlsplit

from museum_storage import BusinessError, encode


class SideUnavailable(Exception):
    """对侧业务库暂不可读写（连接失败或对端 503）。"""


class CorrectionBus:
    """两端各用原库，经 HTTP 交换办理依据；同监听地址承载内部入口。"""

    def __init__(self, base_url):
        self.base_url = base_url.rstrip('/')

    def _post(self, path, body):
        parts = urlsplit(self.base_url)
        try:
            connection = HTTPConnection(parts.hostname, parts.port or 80, timeout=10)
            try:
                connection.request(
                    'POST', path,
                    body=encode(body).encode('utf-8'),
                    headers={'Content-Type': 'application/json'},
                )
                with connection.getresponse() as response:
                    raw = response.read()
                    status = response.status
                    data = json.loads(raw.decode('utf-8'))
            finally:
                connection.close()
        except (OSError, ValueError, json.JSONDecodeError) as error:
            raise SideUnavailable(str(error)) from error
        if status == 503:
            raise SideUnavailable(data.get('error', 'storage_failure'))
        if status == 200:
            return data
        code = data.get('error', 'handoff_failed') if isinstance(data, dict) else 'handoff_failed'
        raise BusinessError(status, code)

    def install(self, pair):
        return self._post('/internal/correction-pairs/install', pair)

    def announce(self, receipt):
        return self._post('/internal/correction-pairs/announce', receipt)

    def deliver_play(self, receipt):
        return self._post('/internal/correction-pairs/play', receipt)

    def withdraw(self, pair_id, request_id):
        return self._post(
            '/internal/correction-pairs/withdraw',
            {'pair_id': pair_id, 'request_id': request_id},
        )

    def fetch_pair(self, pair_id):
        return self._post('/internal/correction-pairs/fetch', {'pair_id': pair_id})
