from dataclasses import asdict, dataclass

from control.dispatch import get_sent_command
from museum_storage import BusinessError, identifier
from sessions.opening import get_session
from sessions.terminals import require_bound_terminal


@dataclass(frozen=True)
class ReportReceipt:
    report_id: str
    session_id: str
    terminal_id: str
    command_id: str
    performance_id: str


def receive_report(sessions, store, lookup_sent_report, session_id, report):
    fields = ReportReceipt.__dataclass_fields__
    if not isinstance(report, dict) or report.keys() != fields.keys():
        raise BusinessError(400, 'invalid_report')
    for value in report.values():
        identifier(value, 'invalid_report')
    session = get_session(sessions, session_id)
    if report['session_id'] != session.session_id:
        raise BusinessError(409, 'wrong_session')
    require_bound_terminal(session, report['terminal_id'])
    try:
        original = asdict(lookup_sent_report(report['report_id']))
    except BusinessError as error:
        if error.code == 'report_not_found':
            raise BusinessError(409, 'report_not_sent') from error
        raise
    if report != original:
        raise BusinessError(409, 'report_conflict')
    command = get_sent_command(store, original['command_id'])
    if (command.session_id, command.terminal_id) != (session.session_id, session.terminal_id):
        raise BusinessError(409, 'command_scope_conflict')
    with store.transaction() as connection:
        previous = store.find_receipt(connection, original['report_id'])
        if previous is not None:
            _, stored = previous
            if stored != original:
                raise BusinessError(409, 'report_conflict')
            return ReportReceipt(**stored)
        store.append_event(connection, session.session_id, 'report_received', original['report_id'], original)
        return ReportReceipt(**original)


def get_received_report(store, connection, session_id, report_id):
    row = store.find_receipt(connection, report_id)
    if row is None or row[1]['session_id'] != session_id:
        raise BusinessError(409, 'report_not_received')
    seq, data = row
    return seq, ReportReceipt(**data)
