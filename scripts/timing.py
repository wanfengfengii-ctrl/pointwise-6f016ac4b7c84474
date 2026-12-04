from dataclasses import dataclass

from museum_storage import BusinessError, positive_integer
from scripts.segments import Segment


@dataclass(frozen=True)
class TimedSegment(Segment):
    start: int
    end: int


def measure_segments(segments, window):
    positive_integer(window, 'invalid_window')
    if not segments:
        raise BusinessError(400, 'invalid_segments')
    cursor = 0
    measured = []
    for segment in segments:
        end = cursor + positive_integer(segment.beats, 'invalid_segment_beats')
        measured.append(TimedSegment(
            segment.segment_id, segment.kind, segment.beats, segment.text, cursor, end
        ))
        cursor = end
    if cursor > window:
        raise BusinessError(409, 'window_exceeded')
    return tuple(measured), cursor
