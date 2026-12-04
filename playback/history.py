from dataclasses import dataclass

from museum_storage import SQLiteFile, encode, event_lookup, event_rows


@dataclass(frozen=True)
class PlaybackEvent:
    seq: int
    kind: str
    data: dict


class PlaybackLedger:
    def __init__(self, path):
        self.db = SQLiteFile(path)

    def initialize(self):
        self.db.create_schema('''
            CREATE TABLE IF NOT EXISTS events (
                seq INTEGER PRIMARY KEY,
                session_id TEXT NOT NULL,
                kind TEXT NOT NULL CHECK (kind IN ('command_accepted', 'performed', 'report_sent')),
                event_key TEXT NOT NULL,
                origin_key TEXT NOT NULL,
                payload TEXT NOT NULL,
                UNIQUE (kind, event_key),
                UNIQUE (kind, origin_key)
            );
            CREATE INDEX IF NOT EXISTS playback_history ON events(session_id, seq);
            CREATE INDEX IF NOT EXISTS playback_latest ON events(session_id, kind, seq);
        ''')

    def transaction(self):
        return self.db.write()

    def append_event(self, connection, session_id, kind, event_key, origin_key, data):
        cursor = connection.execute('''
            INSERT INTO events(session_id, kind, event_key, origin_key, payload)
            VALUES (?, ?, ?, ?, ?)
        ''', (session_id, kind, event_key, origin_key, encode(data)))
        return cursor.lastrowid

    def read_events(self, session_id):
        with self.db.connect() as connection:
            return event_rows(connection, session_id)

    def _by_key(self, connection, kind, key):
        row = connection.execute(
            'SELECT seq, payload FROM events WHERE kind = ? AND event_key = ?', (kind, key)
        ).fetchone()
        return event_lookup(row)

    def _by_origin(self, connection, kind, key):
        row = connection.execute(
            'SELECT seq, payload FROM events WHERE kind = ? AND origin_key = ?', (kind, key)
        ).fetchone()
        return event_lookup(row)

    def find_acceptance(self, connection, command_id):
        return self._by_key(connection, 'command_accepted', command_id)

    def find_performance(self, connection, performance_id):
        return self._by_key(connection, 'performed', performance_id)

    def find_report(self, connection, report_id):
        return self._by_key(connection, 'report_sent', report_id)

    def performance_for_command(self, connection, command_id):
        return self._by_origin(connection, 'performed', command_id)

    def report_for_performance(self, connection, performance_id):
        return self._by_origin(connection, 'report_sent', performance_id)

    def latest_performance(self, connection, session_id):
        row = connection.execute('''
            SELECT seq, payload FROM events
            WHERE session_id = ? AND kind = 'performed' ORDER BY seq DESC LIMIT 1
        ''', (session_id,)).fetchone()
        return event_lookup(row)

    def next_number(self, connection, kind):
        return connection.execute('SELECT COUNT(*) + 1 FROM events WHERE kind = ?', (kind,)).fetchone()[0]


def read_playback_history(ledger, session_id):
    return tuple(PlaybackEvent(*row) for row in ledger.read_events(session_id))


def read_performance_reports(ledger, session_id):
    performances = []
    reports = {}
    for event in read_playback_history(ledger, session_id):
        if event.kind == 'performed':
            performances.append(event.data)
        elif event.kind == 'report_sent':
            reports[event.data['performance_id']] = event.data
    return [(performance, reports.get(performance['performance_id'])) for performance in performances]
