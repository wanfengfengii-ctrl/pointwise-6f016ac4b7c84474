from dataclasses import asdict, dataclass

from museum_storage import identifier
from scripts.segments import Segment, validate_segments


@dataclass(frozen=True)
class ScriptRevision:
    script_id: str
    revision_id: str
    segments: tuple[Segment, ...]

    def to_dict(self):
        return {
            'script_id': self.script_id,
            'revision_id': self.revision_id,
            'segments': [asdict(segment) for segment in self.segments],
        }


def register_revision(catalog, script_id, revision_id, segments):
    revision = ScriptRevision(
        identifier(script_id), identifier(revision_id), validate_segments(segments)
    )
    catalog.save_revision(revision.to_dict())
    return revision


def get_revision(catalog, revision_id):
    data = catalog.load_revision(identifier(revision_id))
    return ScriptRevision(
        data['script_id'], data['revision_id'],
        tuple(Segment(**segment) for segment in data['segments']),
    )
