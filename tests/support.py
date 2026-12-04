from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from tempfile import TemporaryDirectory
from threading import Event, Lock
from unittest import TestCase

from demo import SAMPLE_SEGMENTS, local_server
from sessions.http import initialize_runtime


class Pause:
    def __init__(self, point, key):
        self.point = point
        self.key = key
        self.reached = Event()
        self.resume = Event()
        self._guard = Lock()
        self._used = False

    def __call__(self, point, key):
        if (point, key) != (self.point, self.key):
            return
        with self._guard:
            if self._used:
                return
            self._used = True
        self.reached.set()
        if not self.resume.wait(10):
            raise RuntimeError(f'timed out at {point} for {key}')


class MuseumCase(TestCase):
    def setUp(self):
        self.directory = self.enterContext(TemporaryDirectory(prefix='museum-test-'))
        self.server = self.enterContext(ExitStack())
        self.pauses = []
        self.workers = self.enterContext(ThreadPoolExecutor(max_workers=3))
        self.addCleanup(self._resume_all)
        self.reopen()

    def _checkpoint(self, point, key):
        for pause in tuple(self.pauses):
            pause(point, key)

    def _resume_all(self):
        for pause in self.pauses:
            pause.resume.set()

    def pause(self, point, key):
        gate = Pause(point, key)
        self.pauses.append(gate)
        return gate

    def wait_for(self, gate):
        self.assertTrue(gate.reached.wait(5), (gate.point, gate.key))

    def reopen(self, terminal_ids=('hall-a',)):
        self.server.close()
        self.runtime = initialize_runtime(self.directory, terminal_ids, checkpoint=self._checkpoint)
        self.client = self.server.enter_context(local_server(self.runtime))

    def post(self, path, **body):
        status, result = self.client.request('POST', path, body)
        self.assertEqual(status, 200, (path, result))
        return result

    def get(self, path):
        status, result = self.client.request('GET', path)
        self.assertEqual(status, 200, (path, result))
        return result

    def rejects(self, method, path, status, code, **body):
        request_body = body if method == 'POST' else None
        self.assertEqual(self.client.request(method, path, request_body), (status, {'error': code}))

    def post_later(self, path, **body):
        return self.workers.submit(self.client.request, 'POST', path, body)

    def revise(self, revision_id='rocks-1', segments=None):
        return self.post('/revisions', script_id='rocks', revision_id=revision_id,
                         segments=SAMPLE_SEGMENTS if segments is None else segments)

    def open_day(self, session_id='S', terminal_id='hall-a'):
        self.revise()
        proof = self.post('/proofs', revision_id='rocks-1', window=5)
        return self.post('/sessions', session_id=session_id, proof_id=proof['proof_id'], terminal_id=terminal_id)

    def command(self, request_id='C', segment_id='intro', session_id='S'):
        return self.post('/commands', session_id=session_id, segment_id=segment_id, request_id=request_id)

    def play(self, command_id='C', session_id='S', terminal_id='hall-a'):
        return self.post('/plays', session_id=session_id, terminal_id=terminal_id, command_id=command_id)

    def report(self, performance):
        return self.post('/reports', performance_id=performance['performance_id'])

    def receive(self, original):
        return self.post('/report-receipts', session_id=original['session_id'], report=original)

    def confirm(self, report):
        return self.post('/confirmations', session_id=report['session_id'], report_id=report['report_id'])

    def handover(self, handover_id='H', session_id='S'):
        return self.post('/handovers', session_id=session_id, handover_id=handover_id)

    def fail_archive_commit(self, handover_id):
        # The trigger's INSERT succeeds. The deferred obligation fails at COMMIT.
        db = self.runtime.archive.db
        db.create_schema('''
            CREATE TABLE test_failed_numbers (handover_id TEXT PRIMARY KEY);
            CREATE TABLE test_archive_parents (handover_id TEXT PRIMARY KEY);
            CREATE TABLE test_archive_obligations (
                handover_id TEXT PRIMARY KEY REFERENCES test_archive_parents(handover_id)
                    DEFERRABLE INITIALLY DEFERRED
            );
            CREATE TRIGGER test_fail_archive_commit AFTER INSERT ON handovers
            WHEN EXISTS (SELECT 1 FROM test_failed_numbers WHERE handover_id = NEW.handover_id)
            BEGIN
                INSERT INTO test_archive_obligations VALUES (NEW.handover_id);
            END;
        ''')
        with db.write() as connection:
            connection.execute('INSERT INTO test_failed_numbers VALUES (?)', (handover_id,))
