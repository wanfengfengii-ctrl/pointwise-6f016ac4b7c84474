import json

from museum_storage import encode


class CorrectionPlaybackStore:
    """终端侧勘误档案，随终端原有业务库（playback.sqlite3）提交。"""

    def __init__(self, db):
        self.db = db

    def initialize(self):
        self.db.create_schema('''
            CREATE TABLE IF NOT EXISTS correction_installs (
                pair_id TEXT PRIMARY KEY,
                session_id TEXT NOT NULL,
                original_performance_id TEXT NOT NULL,
                terminal_id TEXT NOT NULL,
                announcement_text TEXT NOT NULL,
                playback_text TEXT NOT NULL,
                beats INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS correction_plays (
                pair_id TEXT PRIMARY KEY,
                receipt_id TEXT NOT NULL,
                request_id TEXT NOT NULL,
                payload TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS correction_announcement_views (
                pair_id TEXT PRIMARY KEY,
                payload TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS correction_withdrawals (
                pair_id TEXT PRIMARY KEY,
                request_id TEXT NOT NULL,
                payload TEXT NOT NULL
            );
        ''')

    def transaction(self):
        return self.db.write()

    def get_install(self, connection, pair_id):
        row = connection.execute(
            'SELECT * FROM correction_installs WHERE pair_id = ?', (pair_id,)
        ).fetchone()
        return None if row is None else dict(row)

    def insert_install(self, connection, pair):
        connection.execute('''
            INSERT INTO correction_installs(
                pair_id, session_id, original_performance_id, terminal_id,
                announcement_text, playback_text, beats
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
        ''', (
            pair['pair_id'], pair['session_id'], pair['original_performance_id'],
            pair['terminal_id'], pair['announcement_text'], pair['playback_text'], pair['beats'],
        ))

    def get_play(self, connection, pair_id):
        row = connection.execute(
            'SELECT payload FROM correction_plays WHERE pair_id = ?', (pair_id,)
        ).fetchone()
        return None if row is None else json.loads(row['payload'])

    def insert_play(self, connection, receipt):
        connection.execute('''
            INSERT INTO correction_plays(pair_id, receipt_id, request_id, payload)
            VALUES (?, ?, ?, ?)
        ''', (receipt['pair_id'], receipt['receipt_id'], receipt['request_id'], encode(receipt)))

    def get_announcement_view(self, connection, pair_id):
        row = connection.execute(
            'SELECT payload FROM correction_announcement_views WHERE pair_id = ?', (pair_id,)
        ).fetchone()
        return None if row is None else json.loads(row['payload'])

    def insert_announcement_view(self, connection, receipt):
        connection.execute('''
            INSERT INTO correction_announcement_views(pair_id, payload)
            VALUES (?, ?)
        ''', (receipt['pair_id'], encode(receipt)))

    def get_withdrawal(self, connection, pair_id):
        row = connection.execute(
            'SELECT payload FROM correction_withdrawals WHERE pair_id = ?', (pair_id,)
        ).fetchone()
        return None if row is None else json.loads(row['payload'])

    def insert_withdrawal(self, connection, pair_id, request_id):
        connection.execute('''
            INSERT INTO correction_withdrawals(pair_id, request_id, payload)
            VALUES (?, ?, ?)
        ''', (pair_id, request_id, encode({'pair_id': pair_id, 'request_id': request_id})))

    def latest_play(self, connection, session_id):
        row = connection.execute('''
            SELECT payload FROM correction_plays
            WHERE json_extract(payload, '$.session_id') = ?
            ORDER BY json_extract(payload, '$.actual_order') DESC LIMIT 1
        ''', (session_id,)).fetchone()
        return None if row is None else json.loads(row['payload'])

    def next_play_number(self, connection):
        return connection.execute('SELECT COUNT(*) + 1 FROM correction_plays').fetchone()[0]
