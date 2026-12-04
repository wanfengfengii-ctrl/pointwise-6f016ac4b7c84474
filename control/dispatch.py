from dataclasses import dataclass

from museum_storage import BusinessError, identifier
from sessions.opening import require_active_session
from sessions.program import find_frozen_segment


@dataclass(frozen=True)
class Command:
    session_id: str
    terminal_id: str
    command_id: str
    segment_id: str
    seq: int


def send_command(admission, store, session_id, segment_id, request_id):
    command_id = identifier(request_id)
    segment_id = identifier(segment_id)
    with admission.active_write(session_id, allow_replay=True) as session, store.transaction() as connection:
        previous = store.find_command(connection, command_id)
        if previous is not None:
            seq, data = previous
            if (data['session_id'], data['segment_id']) != (session.session_id, segment_id):
                raise BusinessError(409, 'request_conflict')
            return Command(**data, seq=seq)
        require_active_session(session)
        segment = find_frozen_segment(session.program, segment_id)
        data = {
            'session_id': session.session_id,
            'terminal_id': session.terminal_id,
            'command_id': command_id,
            'segment_id': segment.segment_id,
        }
        seq = store.append_event(connection, session.session_id, 'command_sent', command_id, data)
        return Command(**data, seq=seq)


def get_sent_command(store, command_id):
    with store.db.connect() as connection:
        row = store.find_command(connection, identifier(command_id))
    if row is None:
        raise BusinessError(404, 'command_not_found')
    seq, data = row
    return Command(**data, seq=seq)
