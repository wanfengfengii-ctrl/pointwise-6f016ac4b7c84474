from dataclasses import dataclass

from museum_storage import BusinessError, identifier, positive_integer


@dataclass(frozen=True)
class Segment:
    segment_id: str
    kind: str
    beats: int
    text: str


def validate_segments(raw_segments):
    if not isinstance(raw_segments, list) or not raw_segments:
        raise BusinessError(400, 'invalid_segments')
    segments = []
    seen = set()
    for source in raw_segments:
        if not isinstance(source, dict):
            raise BusinessError(400, 'invalid_segments')
        segment_id = identifier(source.get('segment_id'), 'invalid_segment_id')
        if segment_id in seen:
            raise BusinessError(400, 'duplicate_segment_id')
        kind = source.get('kind')
        beats = positive_integer(source.get('beats'), 'invalid_segment_beats')
        text = source.get('text', '')
        if kind == 'speech':
            if not isinstance(text, str) or not text.strip():
                raise BusinessError(400, 'invalid_speech_text')
            try:
                text.encode('utf-8')
            except UnicodeError as error:
                raise BusinessError(400, 'invalid_speech_text') from error
        elif kind != 'silence' or text != '':
            raise BusinessError(400, 'invalid_segment_kind_or_text')
        segments.append(Segment(segment_id, kind, beats, text))
        seen.add(segment_id)
    return tuple(segments)
