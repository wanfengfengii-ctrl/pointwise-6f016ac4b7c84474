from dataclasses import dataclass

from control.dispatch import get_sent_command
from museum_storage import BusinessError, identifier
from sessions.opening import require_active_session
from sessions.terminals import require_bound_terminal


@dataclass(frozen=True)
class AcceptedCommand:
    session_id: str
    terminal_id: str
    command_id: str
    segment_id: str
    seq: int


def accept_command(admission, control, ledger, session_id, terminal_id, command_id):
    command_id = identifier(command_id)
    with admission.active_write(session_id, allow_replay=True) as session:
        require_bound_terminal(session, terminal_id)
        command = get_sent_command(control, command_id)
        if (command.session_id, command.terminal_id) != (session.session_id, session.terminal_id):
            raise BusinessError(409, 'command_scope_conflict')
        with ledger.transaction() as connection:
            previous = ledger.find_acceptance(connection, command_id)
            if previous is not None:
                seq, data = previous
                return AcceptedCommand(**data, seq=seq)
            require_active_session(session)
            data = {
                'session_id': command.session_id,
                'terminal_id': command.terminal_id,
                'command_id': command.command_id,
                'segment_id': command.segment_id,
            }
            seq = ledger.append_event(connection, session.session_id, 'command_accepted', command_id, command_id, data)
            return AcceptedCommand(**data, seq=seq)


def get_accepted_command(ledger, connection, command_id):
    row = ledger.find_acceptance(connection, command_id)
    if row is None:
        raise BusinessError(409, 'command_not_accepted')
    seq, data = row
    return AcceptedCommand(**data, seq=seq)
