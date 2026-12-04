from dataclasses import dataclass

from handover.boundary import HandoverBoundary


@dataclass(frozen=True)
class InFlightMessage:
    direction: str
    message_id: str
    sent_seq: int
    message: dict


def list_outstanding(boundary: HandoverBoundary):
    accepted = {
        event.data['command_id'] for event in boundary.playback if event.kind == 'command_accepted'
    }
    received = {
        event.data['report_id'] for event in boundary.control if event.kind == 'report_received'
    }
    forward = [
        InFlightMessage('control_to_play', event.data['command_id'], event.seq, dict(event.data, seq=event.seq))
        for event in boundary.control
        if event.kind == 'command_sent' and event.data['command_id'] not in accepted
    ]
    backward = [
        InFlightMessage('play_to_control', event.data['report_id'], event.seq, dict(event.data))
        for event in boundary.playback
        if event.kind == 'report_sent' and event.data['report_id'] not in received
    ]
    return {'control_to_play': forward, 'play_to_control': backward}
