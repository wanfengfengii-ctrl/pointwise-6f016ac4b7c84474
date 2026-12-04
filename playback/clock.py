from dataclasses import dataclass

from museum_storage import BusinessError, positive_integer


@dataclass(frozen=True)
class ActualSpan:
    start: int
    end: int
    actual_order: int


def assign_actual_span(previous, beats):
    beats = positive_integer(beats, 'invalid_segment_beats')
    if previous is None:
        return ActualSpan(0, beats, 1)
    end = previous['end']
    order = previous['actual_order']
    if type(end) is not int or end <= 0 or type(order) is not int or order <= 0:
        raise BusinessError(409, 'invalid_playback_clock')
    return ActualSpan(end, end + beats, order + 1)
