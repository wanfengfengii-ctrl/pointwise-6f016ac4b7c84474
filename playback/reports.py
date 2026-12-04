from dataclasses import asdict, dataclass

from museum_storage import BusinessError, identifier
from playback.performances import get_performance


@dataclass(frozen=True)
class PlaybackReport:
    report_id: str
    session_id: str
    terminal_id: str
    command_id: str
    performance_id: str


def send_report(ledger, performance_id):
    with ledger.transaction() as connection:
        performance = get_performance(ledger, connection, performance_id)
        previous = ledger.report_for_performance(connection, performance.performance_id)
        if previous is not None:
            return PlaybackReport(**previous[1])
        report = PlaybackReport(
            f'R{ledger.next_number(connection, "report_sent")}', performance.session_id,
            performance.terminal_id, performance.command_id, performance.performance_id,
        )
        ledger.append_event(
            connection, report.session_id, 'report_sent', report.report_id,
            report.performance_id, asdict(report),
        )
        return report


def get_sent_report(ledger, report_id):
    with ledger.db.connect() as connection:
        row = ledger.find_report(connection, identifier(report_id))
    if row is None:
        raise BusinessError(404, 'report_not_found')
    return PlaybackReport(**row[1])
