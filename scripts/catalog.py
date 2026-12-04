import json

from museum_storage import BusinessError, SQLiteFile, encode


class ScriptCatalog:
    def __init__(self, path):
        self.db = SQLiteFile(path)

    def initialize(self):
        self.db.create_schema('''
            CREATE TABLE IF NOT EXISTS revisions (
                revision_id TEXT PRIMARY KEY,
                payload TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS proofs (
                proof_id TEXT PRIMARY KEY,
                revision_id TEXT NOT NULL REFERENCES revisions(revision_id),
                payload TEXT NOT NULL
            );
        ''')

    def save_revision(self, revision):
        with self.db.write() as connection:
            previous = connection.execute(
                'SELECT payload FROM revisions WHERE revision_id = ?',
                (revision['revision_id'],),
            ).fetchone()
            if previous is not None:
                if json.loads(previous['payload']) != revision:
                    raise BusinessError(409, 'revision_conflict')
                return
            connection.execute('INSERT INTO revisions VALUES (?, ?)', (
                revision['revision_id'], encode(revision),
            ))

    def load_revision(self, revision_id):
        with self.db.connect() as connection:
            row = connection.execute(
                'SELECT payload FROM revisions WHERE revision_id = ?', (revision_id,)
            ).fetchone()
        if row is None:
            raise BusinessError(404, 'revision_not_found')
        return json.loads(row['payload'])

    def save_proof(self, proof):
        with self.db.write() as connection:
            connection.execute('''
                INSERT INTO proofs VALUES (?, ?, ?)
                ON CONFLICT(proof_id) DO NOTHING
            ''', (proof['proof_id'], proof['revision_id'], encode(proof)))

    def load_proof(self, proof_id):
        with self.db.connect() as connection:
            row = connection.execute(
                'SELECT payload FROM proofs WHERE proof_id = ?', (proof_id,)
            ).fetchone()
        if row is None:
            raise BusinessError(404, 'proof_not_found')
        return json.loads(row['payload'])
