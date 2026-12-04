import json

from museum_storage import BusinessError, SQLiteFile, encode


class HandoverArchive:
    def __init__(self, path):
        self.db = SQLiteFile(path)

    def initialize(self):
        self.db.create_schema('''
            CREATE TABLE IF NOT EXISTS handovers (
                handover_id TEXT PRIMARY KEY,
                session_id TEXT NOT NULL,
                result TEXT NOT NULL
            );
        ''')

    def _find(self, connection, handover_id, session_id):
        row = connection.execute('''
            SELECT session_id, result FROM handovers WHERE handover_id = ?
        ''', (handover_id,)).fetchone()
        if row is None:
            return None
        if session_id is not None and row['session_id'] != session_id:
            raise BusinessError(409, 'handover_conflict')
        return json.loads(row['result'])

    def get(self, handover_id, session_id=None):
        with self.db.connect() as connection:
            return self._find(connection, handover_id, session_id)

    def save(self, handover_id, session_id, result):
        with self.db.write() as connection:
            previous = self._find(connection, handover_id, session_id)
            if previous is not None:
                return previous
            connection.execute('INSERT INTO handovers VALUES (?, ?, ?)', (handover_id, session_id, encode(result)))
            return result
