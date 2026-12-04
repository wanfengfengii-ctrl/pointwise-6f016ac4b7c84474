from dataclasses import dataclass


@dataclass(frozen=True)
class ControlEvent:
    seq: int
    kind: str
    data: dict


def read_control_history(store, session_id):
    return tuple(ControlEvent(*row) for row in store.read_events(session_id))


def read_confirmed_receipts(store, session_id):
    receipts = {}
    confirmed = {}
    for event in read_control_history(store, session_id):
        if event.kind == 'report_received':
            receipts[event.seq] = event.data
        elif event.kind == 'report_confirmed':
            receipt = receipts.get(event.data['receipt_seq'])
            if receipt is not None and receipt['report_id'] == event.data['report_id']:
                confirmed[receipt['report_id']] = receipt
    return confirmed
