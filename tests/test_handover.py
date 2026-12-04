from tests.support import MuseumCase


MISMATCH = 'HANDOVER_CAUSAL_MISMATCH'


class HandoverTests(MuseumCase):
    def setUp(self):
        super().setUp()
        self.open_day()

    def assert_message_links(self, slip):
        control = slip['control']
        playback = slip['playback']
        commands = [entry for entry in control if entry['kind'] == 'command_sent']
        accepted = [entry for entry in playback if entry['kind'] == 'command_accepted']
        reports = [entry for entry in playback if entry['kind'] == 'report_sent']
        received = [entry for entry in control if entry['kind'] == 'report_received']
        command_ids = [entry['data'].get('command_id') for entry in commands]
        accepted_ids = [entry['data'].get('command_id') for entry in accepted]
        report_ids = [entry['data'].get('report_id') for entry in reports]
        receipt_ids = [entry['data'].get('report_id') for entry in received]
        for identities in (command_ids, accepted_ids, report_ids, receipt_ids):
            self.assertNotIn(None, identities, MISMATCH)
            self.assertEqual(len(set(identities)), len(identities), MISMATCH)
        for entry in accepted:
            matches = [sent['data'] for sent in commands if sent['data']['command_id'] == entry['data']['command_id']]
            self.assertEqual(matches, [entry['data']], MISMATCH)
        for receipt in received:
            matches = [sent['data'] for sent in reports if sent['data']['report_id'] == receipt['data']['report_id']]
            self.assertEqual(matches, [receipt['data']], MISMATCH)
        for entry in reports:
            data = entry['data']
            performed = [item for item in playback if item['kind'] == 'performed'
                         and item['seq'] < entry['seq'] and item['data'].get('performance_id') == data.get('performance_id')]
            self.assertEqual(len(performed), 1, MISMATCH)
            for field in ('command_id', 'terminal_id', 'session_id'):
                self.assertEqual(performed[0]['data'][field], data.get(field), MISMATCH)
        for entry in control:
            if entry['kind'] == 'report_confirmed':
                receipt = [item for item in received if item['seq'] == entry['data'].get('receipt_seq')]
                self.assertEqual(len(receipt), 1, MISMATCH)
                self.assertLess(receipt[0]['seq'], entry['seq'], MISMATCH)
                self.assertEqual(receipt[0]['data']['report_id'], entry['data'].get('report_id'), MISMATCH)
        expected_forward = [key for key in command_ids if key not in accepted_ids]
        expected_backward = [key for key in report_ids if key not in receipt_ids]
        for direction, expected, originals, id_field in (
            ('control_to_play', expected_forward, commands, 'command_id'),
            ('play_to_control', expected_backward, reports, 'report_id'),
        ):
            pending = slip['in_flight'][direction]
            self.assertEqual([item['message_id'] for item in pending], expected, MISMATCH)
            for item in pending:
                self.assertEqual(item['direction'], direction, MISMATCH)
                sent = next(entry for entry in originals if entry['data'][id_field] == item['message_id'])
                self.assertEqual(item['sent_seq'], sent['seq'], MISMATCH)
                message = dict(sent['data'], seq=sent['seq']) if direction == 'control_to_play' else sent['data']
                self.assertEqual(item['message'], message, MISMATCH)

    def test_report_in_flight(self):
        self.command()
        report = self.report(self.play())
        self.rejects('POST', '/confirmations', 409, 'report_not_received', session_id='S', report_id=report['report_id'])
        slip = self.handover()
        self.assert_message_links(slip)
        self.assertEqual(slip['in_flight']['control_to_play'], [])
        self.assertEqual([item['message'] for item in slip['in_flight']['play_to_control']], [report])
        self.receive(report)
        self.confirm(report)
        self.assertEqual(self.handover(), slip)
        self.assertEqual(self.handover('after-receipt')['in_flight']['play_to_control'], [])

    def test_interleaved_read(self):
        original = self.command('C')
        accepted = self.pause('play.accepted', 'C')
        playing = self.post_later('/plays', session_id='S', terminal_id='hall-a', command_id='C')
        self.wait_for(accepted)
        pre_request = self.handover('pre-request')
        self.assertEqual([entry['kind'] for entry in pre_request['playback']], ['command_accepted'])
        early_read = self.pause('handover.playback_read', 'H')
        issuing = self.post_later('/handovers', session_id='S', handover_id='H')
        self.wait_for(early_read)
        try:
            accepted.resume.set()
            status, actual = playing.result(timeout=10)
            self.assertEqual(status, 200, actual)
            report = self.report(actual)
            self.receive(report)
            self.confirm(report)
            later = self.command('N')
            self.assertEqual(later['segment_id'], original['segment_id'])
        finally:
            early_read.resume.set()
        status, slip = issuing.result(timeout=10)
        if (status, slip) == (409, {'error': 'handover_unverifiable'}):
            self.fail(f'{MISMATCH}: no slip for a valid interleaving')
        self.assertEqual(status, 200, slip)
        self.assertEqual(slip['handover_id'], 'H')
        self.assert_message_links(slip)
        current = self.handover('current')
        for side in ('control', 'playback'):
            required = pre_request[side]
            self.assertEqual(slip[side][:len(required)], required, MISMATCH)
            self.assertEqual(current[side][:len(slip[side])], slip[side], MISMATCH)
        self.assertEqual([entry['kind'] for entry in current['control']],
                         ['command_sent', 'report_received', 'report_confirmed', 'command_sent'])
        self.assertEqual([entry['kind'] for entry in current['playback']],
                         ['command_accepted', 'performed', 'report_sent'])
        self.assertEqual([item['message_id'] for item in current['in_flight']['control_to_play']], ['N'])
        self.assertEqual(self.get('/handovers/H'), slip)

    def test_forward_pending(self):
        first = self.command('C1')
        self.command('C2')
        second = self.play('C2')
        self.assertEqual(self.play('C2'), second)
        slip = self.handover()
        self.assert_message_links(slip)
        self.assertEqual([item['message'] for item in slip['in_flight']['control_to_play']], [first])
        self.assertEqual([entry['data']['command_id'] for entry in slip['playback'] if entry['kind'] == 'command_accepted'], ['C2'])

    def test_control_receipt_identity(self):
        self.command('C1')
        self.command('C2')
        first = self.report(self.play('C1'))
        second = self.report(self.play('C2'))
        self.receive(second)
        self.receive(second)
        self.confirm(second)
        slip = self.handover()
        self.assert_message_links(slip)
        self.assertEqual([entry['data'] for entry in slip['control'] if entry['kind'] == 'report_received'], [second])
        self.assertEqual([entry['data']['report_id'] for entry in slip['control'] if entry['kind'] == 'report_confirmed'], [second['report_id']])
        self.assertEqual([item['message'] for item in slip['in_flight']['play_to_control']], [first])

    def test_playback_report_origin(self):
        self.command('C1')
        self.command('C2')
        first = self.play('C1')
        second = self.play('C2')
        self.assertEqual(first['text'], second['text'])
        second_report = self.report(second)
        first_report = self.report(first)
        self.receive(second_report)
        self.confirm(second_report)
        slip = self.handover()
        self.assert_message_links(slip)
        origins = [(entry['data']['report_id'], entry['data']['performance_id'], entry['data']['command_id'])
                   for entry in slip['playback'] if entry['kind'] == 'report_sent']
        self.assertEqual(origins, [(second_report['report_id'], second['performance_id'], 'C2'),
                                   (first_report['report_id'], first['performance_id'], 'C1')])

    def test_pending_from_frozen(self):
        original = self.command()
        gate = self.pause('handover.boundary_selected', 'H')
        issuing = self.post_later('/handovers', session_id='S', handover_id='H')
        self.wait_for(gate)
        try:
            self.assertEqual(self.play()['command_id'], original['command_id'])
        finally:
            gate.resume.set()
        status, slip = issuing.result(timeout=10)
        self.assertEqual(status, 200, slip)
        self.assert_message_links(slip)
        self.assertEqual(slip['playback'], [])
        self.assertEqual([item['message'] for item in slip['in_flight']['control_to_play']], [original])
        self.assertEqual(self.handover('live')['in_flight']['control_to_play'], [])
        self.assertEqual(self.get('/handovers/H'), slip)

    def test_failure_and_readback(self):
        self.command()
        original = self.handover('good')
        self.fail_archive_commit('failed')
        self.rejects('POST', '/handovers', 503, 'storage_failure', session_id='S', handover_id='failed')
        self.rejects('GET', '/handovers/failed', 404, 'handover_not_found')
        self.assertEqual(self.get('/handovers/good'), original)
        report = self.report(self.play())
        self.receive(report)
        self.confirm(report)
        self.reopen()
        self.rejects('GET', '/handovers/failed', 404, 'handover_not_found')
        self.assertEqual(self.get('/handovers/good'), original)
        self.assertEqual(self.handover('good'), original)
        self.assertEqual(self.handover('fresh')['in_flight']['control_to_play'], [])

    def test_number_conflict(self):
        self.open_day('other')
        gate = self.pause('handover.boundary_selected', 'H')
        issuing = self.post_later('/handovers', session_id='S', handover_id='H')
        self.wait_for(gate)
        try:
            winner = self.handover('H', 'other')
        finally:
            gate.resume.set()
        self.assertEqual(issuing.result(timeout=10), (409, {'error': 'handover_conflict'}))
        self.rejects('POST', '/handovers', 409, 'handover_conflict', session_id='S', handover_id='H')
        self.assertEqual(self.handover('H', 'other'), winner)
        self.assertEqual(self.get('/handovers/H'), winner)

    def test_reinitialize_archives(self):
        self.command()
        original = self.handover('old')
        self.reopen()
        self.assertEqual(self.get('/handovers/old'), original)
        self.command('C2', 'pause')
        self.assertEqual(len(self.handover('new')['control']), 2)
        self.reopen()
        self.assertEqual(self.handover('old'), original)
