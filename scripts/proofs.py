from dataclasses import asdict, dataclass

from museum_storage import identifier
from scripts.revisions import get_revision
from scripts.timing import TimedSegment, measure_segments


@dataclass(frozen=True)
class TimingProof:
    proof_id: str
    revision_id: str
    window: int
    total: int
    segments: tuple[TimedSegment, ...]

    def to_dict(self):
        return {
            'proof_id': self.proof_id,
            'revision_id': self.revision_id,
            'window': self.window,
            'total': self.total,
            'segments': [asdict(segment) for segment in self.segments],
        }


def create_proof(catalog, revision_id, window):
    revision = get_revision(catalog, revision_id)
    timed, total = measure_segments(revision.segments, window)
    proof = TimingProof(f'{revision.revision_id}:{window}', revision.revision_id, window, total, timed)
    catalog.save_proof(proof.to_dict())
    return proof


def get_proof(catalog, proof_id):
    data = catalog.load_proof(identifier(proof_id))
    data['segments'] = tuple(TimedSegment(**segment) for segment in data['segments'])
    return TimingProof(**data)
