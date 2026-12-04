import json

from museum_storage import encode


class CorrectionControlStore:
    """控台侧勘误档案，随控台原有业务库（control.sqlite3）提交。"""

    def __init__(self, db):
        self.db = db

    def initialize(self):
        self.db.create_schema('''
            CREATE TABLE IF NOT EXISTS correction_pairs (
                pair_id TEXT PRIMARY KEY,
                session_id TEXT NOT NULL,
                original_performance_id TEXT NOT NULL,
                terminal_id TEXT NOT NULL,
                announcement_text TEXT NOT NULL,
                playback_text TEXT NOT NULL,
                beats INTEGER NOT NULL,
                installed INTEGER NOT NULL DEFAULT 0,
                UNIQUE (session_id)
            );
            CREATE TABLE IF NOT EXISTS correction_requests (
                action TEXT NOT NULL,
                request_id TEXT NOT NULL,
                pair_id TEXT NOT NULL,
                params TEXT NOT NULL,
                PRIMARY KEY (action, request_id)
            );
            CREATE TABLE IF NOT EXISTS correction_announcements (
                pair_id TEXT PRIMARY KEY,
                receipt_id TEXT NOT NULL,
                request_id TEXT NOT NULL,
                payload TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS correction_playback_views (
                pair_id TEXT PRIMARY KEY,
                receipt_id TEXT NOT NULL,
                payload TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS correction_withdrawals (
                pair_id TEXT PRIMARY KEY,
                request_id TEXT NOT NULL,
                receipt_id TEXT NOT NULL,
                payload TEXT NOT NULL
            );
        ''')

    def transaction(self):
        return self.db.write()

    @staticmethod
    def _decode(row):
        if row is None:
            return None
        data = dict(row)
        return data

    def get_pair(self, connection, pair_id):
        row = connection.execute(
            'SELECT * FROM correction_pairs WHERE pair_id = ?', (pair_id,)
        ).fetchone()
        return self._decode(row)

    def pair_for_session(self, connection, session_id):
        row = connection.execute(
            'SELECT * FROM correction_pairs WHERE session_id = ?', (session_id,)
        ).fetchone()
        return self._decode(row)

    def insert_pair(self, connection, pair):
        connection.execute('''
            INSERT INTO correction_pairs(
                pair_id, session_id, original_performance_id, terminal_id,
                announcement_text, playback_text, beats, installed
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 0)
        ''', (
            pair['pair_id'], pair['session_id'], pair['original_performance_id'],
            pair['terminal_id'], pair['announcement_text'], pair['playback_text'],
            pair['beats'],
        ))

    def mark_installed(self, connection, pair_id):
        connection.execute(
            'UPDATE correction_pairs SET installed = 1 WHERE pair_id = ?', (pair_id,)
        )

    def find_request(self, connection, action, request_id):
        row = connection.execute('''
            SELECT pair_id, params FROM correction_requests
            WHERE action = ? AND request_id = ?
        ''', (action, request_id)).fetchone()
        if row is None:
            return None
        return row['pair_id'], json.loads(row['params'])

    def record_request(self, connection, action, request_id, pair_id, params):
        connection.execute('''
            INSERT INTO correction_requests(action, request_id, pair_id, params)
            VALUES (?, ?, ?, ?)
        ''', (action, request_id, pair_id, encode(params)))

    def get_announcement(self, connection, pair_id):
        row = connection.execute(
            'SELECT payload FROM correction_announcements WHERE pair_id = ?', (pair_id,)
        ).fetchone()
        return None if row is None else json.loads(row['payload'])

    def add_announcement(self, connection, receipt):
        connection.execute('''
            INSERT INTO correction_announcements(pair_id, receipt_id, request_id, payload)
            VALUES (?, ?, ?, ?)
        ''', (
            receipt['pair_id'], receipt['receipt_id'], receipt['request_id'], encode(receipt),
        ))

    def get_playback_view(self, connection, pair_id):
        row = connection.execute(
            'SELECT payload FROM correction_playback_views WHERE pair_id = ?', (pair_id,)
        ).fetchone()
        return None if row is None else json.loads(row['payload'])

    def add_playback_view(self, connection, receipt):
        connection.execute('''
            INSERT INTO correction_playback_views(pair_id, receipt_id, payload)
            VALUES (?, ?, ?)
        ''', (receipt['pair_id'], receipt['receipt_id'], encode(receipt)))

    def get_withdrawal(self, connection, pair_id):
        row = connection.execute(
            'SELECT payload FROM correction_withdrawals WHERE pair_id = ?', (pair_id,)
        ).fetchone()
        return None if row is None else json.loads(row['payload'])

    def add_withdrawal(self, connection, receipt):
        connection.execute('''
            INSERT INTO correction_withdrawals(pair_id, request_id, receipt_id, payload)
            VALUES (?, ?, ?, ?)
        ''', (
            receipt['pair_id'], receipt['request_id'], receipt['receipt_id'], encode(receipt),
        ))

    def next_announcement_number(self, connection):
        return connection.execute(
            'SELECT COUNT(*) + 1 FROM correction_announcements'
        ).fetchone()[0]

    def next_withdrawal_number(self, connection):
        return connection.execute(
            'SELECT COUNT(*) + 1 FROM correction_withdrawals'
        ).fetchone()[0]
