from tests.support import MuseumCase


class PerformanceTests(MuseumCase):
    def setUp(self):
        super().setUp()
        self.open_day()

    def test_full_exchange(self):
        command = self.command()
        played = self.play()
        report = self.report(played)
        receipt = self.receive(report)
        confirmation = self.confirm(report)
        self.assertEqual(played['command_id'], command['command_id'])
        self.assertEqual((played['start'], played['end'], played['actual_order']), (0, 2, 1))
        self.assertEqual(report['performance_id'], played['performance_id'])
        self.assertEqual(report['command_id'], command['command_id'])
        self.assertEqual(report, receipt)
        self.assertEqual(confirmation['report_id'], report['report_id'])
        self.assertEqual(self.report(played), report)
        self.assertEqual(self.receive(report), receipt)
        self.assertEqual(self.confirm(report), confirmation)
        slip = self.handover()
        self.assertEqual([entry['kind'] for entry in slip['control']], ['command_sent', 'report_received', 'report_confirmed'])
        self.assertEqual([entry['kind'] for entry in slip['playback']], ['command_accepted', 'performed', 'report_sent'])
        self.assertEqual(slip['control'][1]['seq'], confirmation['receipt_seq'])
        self.assertEqual(slip['control'][1]['data'], report)
        self.assertEqual(slip['playback'][2]['data'], report)
        self.assertEqual(slip['in_flight'], {'control_to_play': [], 'play_to_control': []})

    def test_actual_tape(self):
        self.command('C1', 'intro')
        self.command('C2', 'pause')
        self.command('C3', 'detail')
        executions = [self.play(key) for key in ('C2', 'C3', 'C1')]
        self.assertEqual([(item['segment_id'], item['start'], item['end'], item['actual_order']) for item in executions], [
            ('pause', 0, 1, 1), ('detail', 1, 3, 2), ('intro', 3, 5, 3),
        ])
        self.assertEqual((executions[0]['kind'], executions[0]['text']), ('silence', ''))
        for execution in reversed(executions):
            report = self.report(execution)
            self.receive(report)
            self.confirm(report)
        closed = self.post('/sessions/S/close')
        self.assertEqual([item['performance_id'] for item in closed['summary']], [item['performance_id'] for item in executions])
        self.assertEqual(self.play('C2'), executions[0])

    def test_report_conflict(self):
        self.open_day('other')
        first = self.command()
        self.rejects('POST', '/plays', 409, 'wrong_terminal', session_id='S', terminal_id='unknown', command_id='C')
        self.rejects('POST', '/plays', 409, 'command_scope_conflict', session_id='other', terminal_id='hall-a', command_id='C')
        self.rejects('POST', '/reports', 404, 'performance_not_found', performance_id='missing')
        report = self.report(self.play())
        self.rejects('POST', '/report-receipts', 409, 'wrong_session', session_id='other', report=report)
        self.rejects('POST', '/report-receipts', 409, 'wrong_terminal', session_id='S', report=dict(report, terminal_id='another'))
        self.rejects('POST', '/report-receipts', 409, 'report_not_sent', session_id='S', report=dict(report, report_id='invented'))
        self.rejects('POST', '/report-receipts', 409, 'report_conflict', session_id='S', report=dict(report, performance_id='other'))
        self.rejects('POST', '/confirmations', 409, 'report_not_received', session_id='S', report_id=report['report_id'])
        self.assertEqual(self.receive(report)['command_id'], first['command_id'])
        self.rejects('POST', '/report-receipts', 409, 'report_conflict', session_id='S', report=dict(report, command_id='substitute'))
        self.assertEqual(self.receive(report), report)

    def test_repeated_command(self):
        first = self.command('C1')
        played = self.play('C1')
        self.assertEqual(self.command('C1'), first)
        self.assertEqual(self.play('C1'), played)
        self.assertEqual(self.play('C1'), played)
        second = self.command('C2')
        self.assertNotEqual(second['command_id'], first['command_id'])
        another = self.play('C2')
        self.assertNotEqual(another['performance_id'], played['performance_id'])
        self.assertEqual(another['text'], played['text'])
        self.assertEqual((another['start'], another['end'], another['actual_order']), (2, 4, 2))
        self.assertEqual([event['kind'] for event in self.handover()['playback']],
                         ['command_accepted', 'performed', 'command_accepted', 'performed'])

    def test_request_conflict(self):
        first = self.command()
        self.open_day('other')
        self.rejects('POST', '/commands', 409, 'request_conflict', session_id='S', segment_id='pause', request_id='C')
        self.rejects('POST', '/commands', 409, 'request_conflict', session_id='other', segment_id='intro', request_id='C')
        self.rejects('POST', '/commands', 409, 'segment_not_in_program', session_id='S', segment_id='extra', request_id='new')
        self.assertEqual(self.command(), first)
        self.assertEqual(self.handover('other-cut', 'other')['control'], [])

    def test_resume_accepted(self):
        self.command()
        gate = self.pause('play.accepted', 'C')
        first = self.post_later('/plays', session_id='S', terminal_id='hall-a', command_id='C')
        self.wait_for(gate)
        early = self.handover('accepted-only')
        self.assertEqual([event['kind'] for event in early['playback']], ['command_accepted'])
        self.assertEqual(early['in_flight']['control_to_play'], [])
        try:
            resumed = self.play()
            self.assertEqual((resumed['start'], resumed['end'], resumed['actual_order']), (0, 2, 1))
        finally:
            gate.resume.set()
        self.assertEqual(first.result(timeout=10), (200, resumed))
        self.assertEqual([event['kind'] for event in self.handover()['playback']], ['command_accepted', 'performed'])
