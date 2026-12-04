from dataclasses import asdict

from control.history import read_control_history
from handover.boundary import select_boundary, validate_boundary
from handover.outstanding import list_outstanding
from museum_storage import identifier
from playback.history import read_playback_history
from sessions.opening import get_session


def issue_handover(sessions, control, playback, archive, session_id, handover_id, notify=None):
    handover_id = identifier(handover_id)
    session_id = identifier(session_id)
    previous = archive.get(handover_id, session_id)
    if previous is not None:
        return previous
    get_session(sessions, session_id)
    terminal_history = read_playback_history(playback, session_id)
    if notify is not None:
        notify('handover.playback_read', handover_id)
    control_history = read_control_history(control, session_id)
    boundary = select_boundary(control_history, terminal_history)
    validate_boundary(boundary)
    if notify is not None:
        notify('handover.boundary_selected', handover_id)
    outstanding = list_outstanding(boundary)
    result = {
        'status': 'issued',
        'handover_id': handover_id,
        'session_id': session_id,
        'control': [asdict(event) for event in boundary.control],
        'playback': [asdict(event) for event in boundary.playback],
        'in_flight': {direction: [asdict(message) for message in messages] for direction, messages in outstanding.items()},
    }
    return archive.save(handover_id, session_id, result)
