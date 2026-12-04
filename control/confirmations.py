from dataclasses import asdict, dataclass

from control.reports import get_received_report
from museum_storage import identifier


@dataclass(frozen=True)
class Confirmation:
    session_id: str
    report_id: str
    receipt_seq: int


def confirm_report(store, session_id, report_id):
    session_id = identifier(session_id)
    report_id = identifier(report_id)
    with store.transaction() as connection:
        receipt_seq, receipt = get_received_report(store, connection, session_id, report_id)
        previous = store.find_confirmation(connection, receipt.report_id)
        if previous is not None:
            return Confirmation(**previous[1])
        confirmation = Confirmation(receipt.session_id, receipt.report_id, receipt_seq)
        store.append_event(connection, session_id, 'report_confirmed', receipt.report_id, asdict(confirmation))
        return confirmation
