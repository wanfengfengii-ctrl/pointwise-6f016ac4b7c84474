from dataclasses import dataclass

from control.history import ControlEvent
from museum_storage import BusinessError
from playback.history import PlaybackEvent


@dataclass(frozen=True)
class HandoverBoundary:
    control: tuple[ControlEvent, ...]
    playback: tuple[PlaybackEvent, ...]


def _fail():
    raise BusinessError(409, 'handover_unverifiable')


def _identity(data, field):
    value = data.get(field)
    if not isinstance(value, str) or not value:
        _fail()
    return value


def _match(left, right, fields):
    if right is None or any(left.get(field) is None or left[field] != right.get(field) for field in fields):
        _fail()


def select_boundary(control, playback):
    sent_reports = {
        _identity(event.data, 'report_id') for event in playback if event.kind == 'report_sent'
    }
    for offset, event in enumerate(control):
        if event.kind != 'report_received':
            continue
        if _identity(event.data, 'report_id') not in sent_reports:
            # With playback read first, this receive committed after that read.
            # Any dispatch that the earlier playback prefix accepted precedes it.
            return HandoverBoundary(tuple(control[:offset]), tuple(playback))
    return HandoverBoundary(tuple(control), tuple(playback))


def validate_boundary(boundary):
    command_fields = ('session_id', 'terminal_id', 'command_id', 'segment_id')
    report_fields = ('session_id', 'terminal_id', 'command_id', 'performance_id')
    commands = {
        _identity(event.data, 'command_id'): event.data
        for event in boundary.control if event.kind == 'command_sent'
    }
    accepts = {}
    performances = {}
    reports = {}
    for event in boundary.playback:
        data = event.data
        if event.kind == 'command_accepted':
            command_id = _identity(data, 'command_id')
            _match(data, commands.get(command_id), command_fields)
            accepts[command_id] = data
        elif event.kind == 'performed':
            _match(data, accepts.get(_identity(data, 'command_id')), command_fields)
            performances[_identity(data, 'performance_id')] = data
        elif event.kind == 'report_sent':
            _match(data, performances.get(_identity(data, 'performance_id')), report_fields)
            reports[_identity(data, 'report_id')] = data
        else:
            _fail()
    receipts = {}
    for event in boundary.control:
        data = event.data
        if event.kind == 'report_received':
            original = reports.get(_identity(data, 'report_id'))
            _match(data, original, (*report_fields, 'report_id'))
            receipts[event.seq] = data
        elif event.kind == 'report_confirmed':
            receipt = receipts.get(data.get('receipt_seq'))
            _match(data, receipt, ('session_id', 'report_id'))
        elif event.kind != 'command_sent':
            _fail()
