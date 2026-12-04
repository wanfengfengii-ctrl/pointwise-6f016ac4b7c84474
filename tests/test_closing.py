from tests.support import MuseumCase


class ClosingTests(MuseumCase):
    def setUp(self):
        super().setUp()
        self.open_day()

    def test_close_after_confirmation(self):
        command = self.command()
        played = self.play()
        self.rejects('POST', '/sessions/S/close', 409, 'performance_unconfirmed')
        self.assertEqual(self.get('/sessions/S')['status'], 'active')
        report = self.report(played)
        fixed = self.handover()
        self.receive(report)
        self.confirm(report)
        closed = self.post('/sessions/S/close')
        self.assertEqual(closed['status'], 'closed')
        self.assertEqual(closed['summary'], [dict(played, report_id=report['report_id'])])
        self.reopen()
        self.assertEqual(self.get('/sessions/S'), closed)
        self.assertEqual(self.post('/sessions/S/close'), closed)
        self.assertEqual(self.get('/handovers/H'), fixed)
        self.assertEqual(self.command(), command)
        self.assertEqual(self.play(), played)
        self.rejects('POST', '/commands', 409, 'session_closed', session_id='S', segment_id='intro', request_id='new')

    def test_received_not_confirmed(self):
        self.command()
        report = self.report(self.play())
        self.receive(report)
        self.rejects('POST', '/sessions/S/close', 409, 'performance_unconfirmed')
        self.assertEqual(self.get('/sessions/S')['status'], 'active')
        self.assertIsNone(self.get('/sessions/S')['summary'])
        self.confirm(report)
        self.assertEqual(self.post('/sessions/S/close')['summary'][0]['report_id'], report['report_id'])

    def test_reopen_state(self):
        self.command('C1')
        first = self.play('C1')
        report = self.report(first)
        self.receive(report)
        self.confirm(report)
        before = self.handover('before')
        self.reopen()
        self.assertEqual(self.get('/sessions/S')['status'], 'active')
        self.assertEqual(self.play('C1'), first)
        self.assertEqual(self.report(first), report)
        self.assertEqual(self.receive(report), report)
        self.command('C2', 'pause')
        second = self.play('C2')
        self.assertEqual((second['actual_order'], second['start'], second['end']), (2, 2, 3))
        second_report = self.report(second)
        self.assertNotEqual(second_report['report_id'], report['report_id'])
        after = self.handover('after')
        for side in ('control', 'playback'):
            self.assertEqual(after[side][:len(before[side])], before[side])
            sequences = [event['seq'] for event in after[side]]
            self.assertEqual(sequences, sorted(set(sequences)))
        self.receive(second_report)
        self.confirm(second_report)
        closed = self.post('/sessions/S/close')
        self.assertEqual([item['command_id'] for item in closed['summary']], ['C1', 'C2'])
        self.reopen()
        self.assertEqual(self.get('/sessions/S'), closed)
        self.assertEqual(self.get('/handovers/before'), before)
