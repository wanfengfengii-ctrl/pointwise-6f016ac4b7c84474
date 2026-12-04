from control.history import read_confirmed_receipts
from museum_storage import BusinessError
from playback.history import read_performance_reports
from sessions.opening import save_closed_session


def build_close_summary(performance_reports, confirmed_receipts):
    summary = []
    for performance, report in performance_reports:
        receipt = None if report is None else confirmed_receipts.get(report['report_id'])
        if receipt is None or receipt != report:
            raise BusinessError(409, 'performance_unconfirmed')
        summary.append(dict(performance, report_id=report['report_id']))
    return summary


def close_session(admission, control, playback, session_id):
    with admission.close_check(session_id) as session:
        if session.status == 'closed':
            return session
        performances = read_performance_reports(playback, session.session_id)
        receipts = read_confirmed_receipts(control, session.session_id)
        summary = build_close_summary(performances, receipts)
        return save_closed_session(admission.db, session, summary)
