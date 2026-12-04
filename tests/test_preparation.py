from demo import SAMPLE_SEGMENTS
from tests.support import MuseumCase


class PreparationTests(MuseumCase):
    def test_exact_window(self):
        self.revise()
        proof = self.post('/proofs', revision_id='rocks-1', window=5)
        self.assertEqual(proof['total'], 5)
        self.assertEqual([(item['start'], item['end']) for item in proof['segments']], [(0, 2), (2, 3), (3, 5)])
        self.assertEqual([item['segment_id'] for item in proof['segments']], ['intro', 'pause', 'detail'])
        self.assertEqual(proof['segments'][1]['kind'], 'silence')
        opened = self.post('/sessions', session_id='S', proof_id=proof['proof_id'], terminal_id='hall-a')
        newer = [dict(SAMPLE_SEGMENTS[2], beats=3), dict(SAMPLE_SEGMENTS[0], text='更新后的讲词。'), SAMPLE_SEGMENTS[1]]
        self.revise('rocks-2', newer)
        self.assertEqual(self.get('/revisions/rocks-2')['segments'][0]['beats'], 3)
        self.assertEqual(self.get('/sessions/S'), opened)
        self.assertEqual(opened['program']['revision_id'], 'rocks-1')
        self.assertEqual(opened['program']['segments'], proof['segments'])
        self.command()
        self.assertEqual(self.play()['text'], SAMPLE_SEGMENTS[0]['text'])

    def test_reinitialize_revision(self):
        self.reopen(('hall-a', 'quiet-hall'))
        opened = self.open_day(terminal_id='quiet-hall')
        modified = [dict(SAMPLE_SEGMENTS[0], text='夜班修改。', beats=3)]
        revision = self.revise('night-edit', modified)
        self.reopen()
        self.assertEqual(self.get('/revisions/night-edit'), revision)
        self.assertEqual(self.get('/sessions/S'), opened)
        proof = self.post('/proofs', revision_id='night-edit', window=3)
        late = self.post('/sessions', session_id='night', proof_id=proof['proof_id'], terminal_id='quiet-hall')
        self.assertEqual(late['program']['segments'][0]['text'], '夜班修改。')
        self.rejects('POST', '/revisions', 409, 'revision_conflict',
                     script_id='rocks', revision_id='night-edit', segments=SAMPLE_SEGMENTS)
        self.assertEqual(self.get('/revisions/night-edit'), revision)

    def test_invalid_binding(self):
        self.revise()
        proof = self.post('/proofs', revision_id='rocks-1', window=5)
        self.rejects('POST', '/sessions', 409, 'unknown_terminal',
                     session_id='S', proof_id=proof['proof_id'], terminal_id='unknown')
        self.rejects('GET', '/sessions/S', 404, 'session_not_found')
        self.rejects('POST', '/sessions', 404, 'proof_not_found',
                     session_id='S', proof_id='absent', terminal_id='hall-a')
        self.rejects('GET', '/sessions/S', 404, 'session_not_found')

    def test_silence_counts(self):
        self.revise()
        self.rejects('POST', '/proofs', 409, 'window_exceeded', revision_id='rocks-1', window=4)
        self.rejects('POST', '/sessions', 404, 'proof_not_found',
                     session_id='S', proof_id='rocks-1:4', terminal_id='hall-a')
        self.rejects('GET', '/sessions/S', 404, 'session_not_found')
        exact = self.post('/proofs', revision_id='rocks-1', window=5)
        self.assertEqual(exact['total'], 5)

    def test_invalid_segments(self):
        bad_segments = [
            ([], 'invalid_segments'),
            (None, 'invalid_segments'),
            ([SAMPLE_SEGMENTS[0], SAMPLE_SEGMENTS[0]], 'duplicate_segment_id'),
            ([{'kind': 'silence', 'beats': 1}], 'invalid_segment_id'),
            ([{'segment_id': 'x', 'kind': 'silence'}], 'invalid_segment_beats'),
            ([dict(SAMPLE_SEGMENTS[1], kind='video')], 'invalid_segment_kind_or_text'),
            ([dict(SAMPLE_SEGMENTS[0], text=' ')], 'invalid_speech_text'),
        ]
        bad_segments.extend(([dict(SAMPLE_SEGMENTS[1], beats=value)], 'invalid_segment_beats')
                            for value in (0, -1, True, 1.0, None, '1'))
        for segments, code in bad_segments:
            with self.subTest(segments=segments):
                self.rejects('POST', '/revisions', 400, code,
                             script_id='rocks', revision_id='bad', segments=segments)
                self.rejects('GET', '/revisions/bad', 404, 'revision_not_found')
        self.revise()
        for window in (0, -1, True, 5.0, None, '5'):
            with self.subTest(window=window):
                self.rejects('POST', '/proofs', 400, 'invalid_window', revision_id='rocks-1', window=window)
        self.rejects('POST', '/proofs', 400, 'invalid_window', revision_id='rocks-1')
