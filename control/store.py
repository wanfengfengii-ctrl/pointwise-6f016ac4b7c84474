from museum_storage import SQLiteFile, encode, event_lookup, event_rows


class ControlStore:
    def __init__(self, path):
        self.db = SQLiteFile(path)

    def initialize(self):
        self.db.create_schema('''
            CREATE TABLE IF NOT EXISTS events (
                seq INTEGER PRIMARY KEY,
                session_id TEXT NOT NULL,
                kind TEXT NOT NULL CHECK (kind IN ('command_sent', 'report_received', 'report_confirmed')),
                event_key TEXT NOT NULL,
                payload TEXT NOT NULL,
                UNIQUE (kind, event_key)
            );
            CREATE INDEX IF NOT EXISTS control_history ON events(session_id, seq);
        ''')

    def transaction(self):
        return self.db.write()

    def _find(self, connection, kind, event_key):
        row = connection.execute('''
            SELECT seq, payload FROM events WHERE kind = ? AND event_key = ?
        ''', (kind, event_key)).fetchone()
        return event_lookup(row)

    def find_command(self, connection, command_id):
        return self._find(connection, 'command_sent', command_id)

    def find_receipt(self, connection, report_id):
        return self._find(connection, 'report_received', report_id)

    def find_confirmation(self, connection, report_id):
        return self._find(connection, 'report_confirmed', report_id)

    def append_event(self, connection, session_id, kind, event_key, data):
        cursor = connection.execute('''
            INSERT INTO events(session_id, kind, event_key, payload) VALUES (?, ?, ?, ?)
        ''', (session_id, kind, event_key, encode(data)))
        return cursor.lastrowid

    def read_events(self, session_id):
        with self.db.connect() as connection:
            return event_rows(connection, session_id)
