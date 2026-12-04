import json
import sqlite3
from contextlib import closing, contextmanager


class BusinessError(Exception):
    def __init__(self, status, code):
        super().__init__(code)
        self.status = status
        self.code = code


def identifier(value, code='invalid_identifier'):
    if not isinstance(value, str) or not value.strip():
        raise BusinessError(400, code)
    if any(ord(char) < 32 for char in value):
        raise BusinessError(400, code)
    try:
        value.encode('utf-8')
    except UnicodeError as error:
        raise BusinessError(400, code) from error
    return value


def positive_integer(value, code):
    if type(value) is not int or value <= 0:
        raise BusinessError(400, code)
    return value


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)


class SQLiteFile:
    def __init__(self, path):
        self.path = path

    @contextmanager
    def connect(self):
        with closing(sqlite3.connect(self.path, timeout=5)) as connection:
            connection.row_factory = sqlite3.Row
            connection.execute('PRAGMA foreign_keys = ON')
            yield connection

    @contextmanager
    def write(self):
        with self.connect() as connection, connection:
            connection.execute('BEGIN IMMEDIATE')
            yield connection

    def create_schema(self, sql):
        with self.connect() as connection:
            connection.executescript(sql)


def event_rows(connection, session_id):
    rows = connection.execute(
        'SELECT seq, kind, payload FROM events WHERE session_id = ? ORDER BY seq',
        (session_id,),
    )
    return [(row['seq'], row['kind'], json.loads(row['payload'])) for row in rows]


def event_lookup(row):
    if row is None:
        return None
    return row['seq'], json.loads(row['payload'])
