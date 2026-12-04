import json
from contextlib import closing, contextmanager
from http.client import HTTPConnection
from tempfile import TemporaryDirectory
from threading import Thread

from sessions.http import initialize_runtime, serve


SAMPLE_SEGMENTS = [
    {'segment_id': 'intro', 'kind': 'speech', 'text': '请听第一件展品的介绍。', 'beats': 2},
    {'segment_id': 'pause', 'kind': 'silence', 'beats': 1},
    {'segment_id': 'detail', 'kind': 'speech', 'text': '请留意标本边缘。', 'beats': 2},
]


class MuseumClient:
    def __init__(self, port):
        self.port = port

    def request(self, method, path, body=None):
        payload = None if body is None else json.dumps(body, ensure_ascii=False).encode('utf-8')
        with closing(HTTPConnection('127.0.0.1', self.port, timeout=15)) as connection:
            connection.request(method, path, body=payload, headers={'Content-Type': 'application/json'})
            with connection.getresponse() as response:
                return response.status, json.loads(response.read())

    def call(self, method, path, body=None):
        status, result = self.request(method, path, body)
        if status != 200:
            raise RuntimeError(f'{method} {path} returned {status}: {result}')
        return result


@contextmanager
def local_server(runtime):
    with serve(runtime, 0) as server:
        worker = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.05}, daemon=True)
        worker.start()
        try:
            yield MuseumClient(server.server_port)
        finally:
            server.shutdown()
            worker.join()


def scenario(case_id, supplied, expected, actual, downstream_expected, downstream_actual, paths, oracle):
    assert actual == expected, (case_id, expected, actual)
    assert downstream_actual == downstream_expected, (case_id, downstream_expected, downstream_actual)
    record = {
        'case_id': case_id, 'input': supplied, 'expected': expected, 'actual': actual,
        'downstream_expected': downstream_expected, 'downstream_actual': downstream_actual,
        'code_paths': paths, 'oracle': oracle,
    }
    print('POINTWISE_SCENARIO ' + json.dumps(record, ensure_ascii=False, sort_keys=True))


def spans(segments):
    return [[segment['start'], segment['end']] for segment in segments]


def run_day(data_dir):
    runtime = initialize_runtime(data_dir)
    with local_server(runtime) as client:
        client.call('POST', '/revisions', {'script_id': 'rocks', 'revision_id': 'rocks-1', 'segments': SAMPLE_SEGMENTS})
        proof = client.call('POST', '/proofs', {'revision_id': 'rocks-1', 'window': 5})
        assert client.request('POST', '/proofs', {'revision_id': 'rocks-1', 'window': 4}) == (409, {'error': 'window_exceeded'})
        opened = client.call('POST', '/sessions', {'session_id': 'morning', 'proof_id': proof['proof_id'], 'terminal_id': 'hall-a'})
        scenario(
            'v1', {'beats': [2, 1, 2], 'window': 5}, {'spans': [[0, 2], [2, 3], [3, 5]], 'total': 5},
            {'spans': spans(proof['segments']), 'total': proof['total']},
            {'revision': 'rocks-1', 'spans': [[0, 2], [2, 3], [3, 5]]},
            {'revision': opened['program']['revision_id'], 'spans': spans(opened['program']['segments'])},
            ['scripts/timing.py', 'scripts/proofs.py', 'sessions/opening.py', 'sessions/program.py'],
            '人工累加 2、1、2 拍，检查开场持有同一修订及校样各段。',
        )
        desk = {'session_id': 'morning'}
        played = []
        reports = []
        for segment_id in ('detail', 'pause', 'intro'):
            command = client.call('POST', '/commands', dict(desk, segment_id=segment_id, request_id=f'go-{segment_id}'))
            performance = client.call('POST', '/plays', dict(desk, terminal_id='hall-a', command_id=command['command_id']))
            report = client.call('POST', '/reports', {'performance_id': performance['performance_id']})
            played.append(performance)
            reports.append(report)
            if segment_id != 'intro':
                client.call('POST', '/report-receipts', dict(desk, report=report))
                client.call('POST', '/confirmations', dict(desk, report_id=report['report_id']))
        fixed = client.call('POST', '/handovers', dict(desk, handover_id='changeover'))
        assert not fixed['in_flight']['control_to_play']
        assert [item['message'] for item in fixed['in_flight']['play_to_control']] == [reports[-1]]
        assert client.request('POST', '/sessions/morning/close', {}) == (409, {'error': 'performance_unconfirmed'})
        client.call('POST', '/report-receipts', dict(desk, report=reports[-1]))
        client.call('POST', '/confirmations', dict(desk, report_id=reports[-1]['report_id']))
        closed = client.call('POST', '/sessions/morning/close', {})
        assert closed['status'] == 'closed'
        scenario(
            'v3.actual_tape', {'play_order': ['detail', 'pause', 'intro'], 'beats': [2, 1, 2]},
            [[0, 2], [2, 3], [3, 5]], spans(played),
            ['detail', 'pause', 'intro'], [item['segment_id'] for item in closed['summary']],
            ['playback/clock.py', 'playback/performances.py', 'sessions/closing.py'],
            '按实际领播顺序累加拍长，按同一顺序核对结场摘要。',
        )
    with local_server(initialize_runtime(data_dir)) as reopened:
        assert reopened.call('GET', '/handovers/changeover') == fixed
        assert reopened.call('GET', '/sessions/morning') == closed
        assert reopened.call('GET', '/revisions/rocks-1')['segments'][1]['kind'] == 'silence'
    print(json.dumps({'handover': fixed, 'closed_session': closed}, ensure_ascii=False, sort_keys=True))


if __name__ == '__main__':
    with TemporaryDirectory(prefix='museum-demo-') as location:
        run_day(location)
