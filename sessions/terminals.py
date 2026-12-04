from museum_storage import BusinessError, SQLiteFile, identifier


class TerminalRegistry:
    def __init__(self, path):
        self.db = SQLiteFile(path)

    def initialize(self, terminal_ids):
        terminals = [(identifier(terminal_id),) for terminal_id in terminal_ids]
        self.db.create_schema('CREATE TABLE IF NOT EXISTS terminals (terminal_id TEXT PRIMARY KEY);')
        with self.db.write() as connection:
            connection.executemany(
                'INSERT INTO terminals VALUES (?) ON CONFLICT(terminal_id) DO NOTHING', terminals
            )

    def require_terminal(self, terminal_id):
        terminal_id = identifier(terminal_id)
        with self.db.connect() as connection:
            row = connection.execute(
                'SELECT terminal_id FROM terminals WHERE terminal_id = ?', (terminal_id,)
            ).fetchone()
        if row is None:
            raise BusinessError(409, 'unknown_terminal')
        return terminal_id


def require_bound_terminal(session, terminal_id):
    if identifier(terminal_id) != session.terminal_id:
        raise BusinessError(409, 'wrong_terminal')
