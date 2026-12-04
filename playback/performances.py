from dataclasses import asdict, dataclass

from museum_storage import BusinessError, identifier
from playback.clock import assign_actual_span, latest_tape_position
from playback.inbox import accept_command, get_accepted_command
from sessions.opening import require_active_session
from sessions.program import find_frozen_segment


@dataclass(frozen=True)
class Performance:
    performance_id: str
    session_id: str
    terminal_id: str
    command_id: str
    segment_id: str
    kind: str
    text: str
    beats: int
    start: int
    end: int
    actual_order: int


def perform_command(admission, control, ledger, session_id, terminal_id, command_id, notify=None,
                    correction_ledger=None):
    accepted = accept_command(admission, control, ledger, session_id, terminal_id, command_id)
    if notify is not None:
        notify('play.accepted', accepted.command_id)
    with admission.active_write(accepted.session_id, allow_replay=True) as session:
        with ledger.transaction() as connection:
            previous = ledger.performance_for_command(connection, accepted.command_id)
            if previous is not None:
                return Performance(**previous[1])
            require_active_session(session)
            actual_acceptance = get_accepted_command(ledger, connection, accepted.command_id)
            if (actual_acceptance.session_id, actual_acceptance.terminal_id) != (session.session_id, session.terminal_id):
                raise BusinessError(409, 'command_scope_conflict')
            segment = find_frozen_segment(session.program, actual_acceptance.segment_id)
            last = ledger.latest_performance(connection, session.session_id)
            correction_last = None
            if correction_ledger is not None:
                with correction_ledger.db.connect() as correction_connection:
                    correction_last = correction_ledger.latest_play(
                        correction_connection, session.session_id
                    )
            span = assign_actual_span(
                latest_tape_position(None if last is None else last[1], correction_last),
                segment.beats,
            )
            performance = Performance(
                f'P{ledger.next_number(connection, "performed")}', session.session_id,
                session.terminal_id, actual_acceptance.command_id, segment.segment_id,
                segment.kind, segment.text, segment.beats, span.start, span.end, span.actual_order,
            )
            ledger.append_event(
                connection, session.session_id, 'performed', performance.performance_id,
                performance.command_id, asdict(performance),
            )
            return performance


def get_performance(ledger, connection, performance_id):
    row = ledger.find_performance(connection, identifier(performance_id))
    if row is None:
        raise BusinessError(404, 'performance_not_found')
    return Performance(**row[1])
