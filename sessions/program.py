from dataclasses import asdict, dataclass, field
from types import MappingProxyType
from typing import Mapping

from museum_storage import BusinessError, identifier
from scripts.timing import TimedSegment


@dataclass(frozen=True)
class FrozenProgram:
    proof_id: str
    revision_id: str
    window: int
    total: int
    segments: tuple[TimedSegment, ...]
    _by_id: Mapping[str, TimedSegment] = field(init=False, repr=False, compare=False)

    def __post_init__(self):
        index = {segment.segment_id: segment for segment in self.segments}
        object.__setattr__(self, '_by_id', MappingProxyType(index))

    def to_dict(self):
        return {
            'proof_id': self.proof_id,
            'revision_id': self.revision_id,
            'window': self.window,
            'total': self.total,
            'segments': [asdict(segment) for segment in self.segments],
        }

    @classmethod
    def from_dict(cls, data):
        segments = tuple(TimedSegment(**segment) for segment in data['segments'])
        return cls(**dict(data, segments=segments))


def freeze_program(proof):
    return FrozenProgram(proof.proof_id, proof.revision_id, proof.window, proof.total, proof.segments)


def find_frozen_segment(program, segment_id):
    segment = program._by_id.get(identifier(segment_id))
    if segment is None:
        raise BusinessError(409, 'segment_not_in_program')
    return segment
