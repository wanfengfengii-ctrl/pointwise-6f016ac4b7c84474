import json
from contextlib import contextmanager
from dataclasses import dataclass
from threading import Lock, RLock

from museum_storage import BusinessError, encode, identifier
from scripts.proofs import get_proof
from sessions.program import FrozenProgram, freeze_program


@dataclass(frozen=True)
class Session:
    session_id: str
    terminal_id: str
    program: FrozenProgram
    status: str
    summary: list | None = None

    def to_dict(self):
        return {
            'session_id': self.session_id,
            'terminal_id': self.terminal_id,
            'program': self.program.to_dict(),
            'status': self.status,
            'summary': self.summary,
        }


class SessionAdmission:
    def __init__(self, db):
        self.db = db
        self._guard = Lock()
        self._locks = {}

    @contextmanager
    def _locked_session(self, session_id):
        session_id = identifier(session_id)
        with self._guard:
            entry = self._locks.setdefault(session_id, [RLock(), 0])
            entry[1] += 1
        try:
            with entry[0]:
                yield get_session(self.db, session_id)
        finally:
            with self._guard:
                entry[1] -= 1
                if not entry[1]:
                    del self._locks[session_id]

    @contextmanager
    def active_write(self, session_id, *, allow_replay=False):
        with self._locked_session(session_id) as session:
            if not allow_replay:
                require_active_session(session)
            yield session

    @contextmanager
    def close_check(self, session_id):
        with self._locked_session(session_id) as session:
            yield session


def initialize_sessions(db):
    db.create_schema('''
        CREATE TABLE IF NOT EXISTS sessions (
            session_id TEXT PRIMARY KEY,
            terminal_id TEXT NOT NULL REFERENCES terminals(terminal_id),
            program TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('active', 'closed')),
            summary TEXT,
            CHECK ((status = 'closed') = (summary IS NOT NULL))
        );
    ''')


def _decode(row):
    summary = None if row['summary'] is None else json.loads(row['summary'])
    program = FrozenProgram.from_dict(json.loads(row['program']))
    return Session(row['session_id'], row['terminal_id'], program, row['status'], summary)


def _find(connection, session_id):
    return connection.execute('SELECT * FROM sessions WHERE session_id = ?', (session_id,)).fetchone()


def open_session(db, catalog, registry, session_id, proof_id, terminal_id):
    session_id = identifier(session_id)
    proof_id = identifier(proof_id)
    terminal_id = identifier(terminal_id)
    with db.write() as connection:
        row = _find(connection, session_id)
        if row is not None:
            current = _decode(row)
            if (current.program.proof_id, current.terminal_id) != (proof_id, terminal_id):
                raise BusinessError(409, 'session_conflict')
            return current
        registry.require_terminal(terminal_id)
        program = freeze_program(get_proof(catalog, proof_id))
        connection.execute('''
            INSERT INTO sessions(session_id, terminal_id, program, status)
            VALUES (?, ?, ?, 'active')
        ''', (session_id, terminal_id, encode(program.to_dict())))
        return Session(session_id, terminal_id, program, 'active')


def get_session(db, session_id):
    with db.connect() as connection:
        row = _find(connection, identifier(session_id))
    if row is None:
        raise BusinessError(404, 'session_not_found')
    return _decode(row)


def require_active_session(session):
    if session.status != 'active':
        raise BusinessError(409, 'session_closed')


def save_closed_session(db, session, summary):
    with db.write() as connection:
        connection.execute('''
            UPDATE sessions SET status = 'closed', summary = ?
            WHERE session_id = ? AND status = 'active'
        ''', (encode(summary), session.session_id))
        return _decode(_find(connection, session.session_id))
