import json
from http.client import RemoteDisconnected
from pathlib import Path

from correction_fixture import deny_database, lose_success_reply
from tests.support import MuseumCase


class CorrectionCase(MuseumCase):
    def confirmed_performance(self, session_id='S', terminal_id='hall-a', request_id=None):
        if request_id is None:
            request_id = f'cmd-{session_id}'
        self.open_day(session_id, terminal_id)
        command = self.command(request_id, 'intro', session_id)
        played = self.play(command['command_id'], session_id, terminal_id)
        report = self.report(played)
        self.receive(report)
        self.confirm(report)
        return played

    def register(self, played, pair_id='E', session_id='S', **overrides):
        body = {
            'pair_id': pair_id, 'session_id': session_id,
            'original_performance_id': played['performance_id'],
            'announcement_text': '勘误：标本发现于 1912 年。',
            'playback_text': '更正刚才的介绍，标本发现于一九一二年。',
            'beats': 2,
        }
        body.update(overrides)
        return self.post('/correction-pairs', **body)

    def register_body(self, played, **overrides):
        body = {
            'pair_id': 'E', 'session_id': 'S',
            'original_performance_id': played['performance_id'],
            'announcement_text': '勘误：标本发现于 1912 年。',
            'playback_text': '更正刚才的介绍，标本发现于一九一二年。',
            'beats': 2,
        }
        body.update(overrides)
        return body

    def publish(self, pair_id='E', request_id='pub-e'):
        return self.post(f'/correction-pairs/{pair_id}/publish', request_id=request_id)

    def play_correction(self, pair_id='E', request_id='play-e', terminal_id='hall-a'):
        return self.post(f'/correction-pairs/{pair_id}/play',
                         request_id=request_id, terminal_id=terminal_id)

    def withdraw(self, pair_id='E', request_id='withdraw-e'):
        return self.post(f'/correction-pairs/{pair_id}/withdraw', request_id=request_id)

    def view(self, pair_id='E'):
        return self.get(f'/correction-pairs/{pair_id}')


class RegistrationTests(CorrectionCase):
    def test_install_identity_and_ready_stage(self):
        played = self.confirmed_performance()
        result = self.register(played)
        self.assertEqual(result, {
            'pair_id': 'E', 'session_id': 'S',
            'original_performance_id': played['performance_id'], 'terminal_id': 'hall-a',
        })
        view = self.view()
        self.assertEqual(view['stage'], 'ready')
        self.assertIsNone(view['announcement_receipt'])
        self.assertIsNone(view['playback_receipt'])
        self.assertIsNone(view['withdrawal_receipt'])
        # 发布前查单不显示公告正文
        self.assertNotIn('announcement_text', json.dumps(view, ensure_ascii=False))

    def test_install_idempotent_and_conflicts(self):
        played = self.confirmed_performance()
        first = self.register(played)
        self.assertEqual(self.register(played), first)
        self.rejects('POST', '/correction-pairs', 409, 'pair_conflict',
                     **dict(self._body(played), beats=3))
        self.rejects('POST', '/correction-pairs', 409, 'pair_already_registered',
                     **dict(self._body(played), pair_id='OTHER'))

    def _body(self, played):
        return {
            'pair_id': 'E', 'session_id': 'S',
            'original_performance_id': played['performance_id'],
            'announcement_text': '勘误：标本发现于 1912 年。',
            'playback_text': '更正刚才的介绍，标本发现于一九一二年。', 'beats': 2,
        }

    def test_invalid_fields(self):
        played = self.confirmed_performance()
        self.rejects('POST', '/correction-pairs', 400, 'invalid_pair_id',
                     **dict(self._body(played), pair_id=' '))
        self.rejects('POST', '/correction-pairs', 400, 'invalid_announcement_text',
                     **dict(self._body(played), announcement_text=''))
        self.rejects('POST', '/correction-pairs', 400, 'invalid_playback_text',
                     **dict(self._body(played), playback_text=None))
        for bad in (0, -2, True, 2.0, '2'):
            self.rejects('POST', '/correction-pairs', 400, 'invalid_beats',
                         **dict(self._body(played), beats=bad))

    def test_unknown_and_scope_references(self):
        played = self.confirmed_performance()
        self.open_day('T')
        self.rejects('GET', '/correction-pairs/E', 404, 'pair_not_found')
        self.rejects('POST', '/correction-pairs', 404, 'performance_not_found',
                     **dict(self._body(played), pair_id='E1', original_performance_id='P999'))
        other = self.confirmed_performance('U')
        self.rejects('POST', '/correction-pairs', 409, 'pair_scope_conflict',
                     **dict(self._body(other), pair_id='E2', session_id='S'))
        # 失败登记不产生有效勘误
        self.rejects('GET', '/correction-pairs/E2', 404, 'pair_not_found')

    def test_original_must_be_confirmed(self):
        self.open_day('U')
        command = self.command('C', 'intro', 'U')
        played = self.play(command['command_id'], 'U')
        self.rejects('POST', '/correction-pairs', 409, 'original_performance_unconfirmed',
                     pair_id='EU', session_id='U',
                     original_performance_id=played['performance_id'],
                     announcement_text='勘误。', playback_text='更正。', beats=1)
        self.rejects('GET', '/correction-pairs/EU', 404, 'pair_not_found')

    def test_closed_session_rejects_new_registration(self):
        played = self.confirmed_performance()
        self.post('/sessions/S/close')
        self.rejects('POST', '/correction-pairs', 409, 'session_closed', **self._body(played))


class FirstExecutionTests(CorrectionCase):
    def setUp(self):
        super().setUp()
        self.played = self.confirmed_performance()
        self.register(self.played)

    def test_publish_then_play_receipts_and_stage(self):
        announcement = self.publish()
        self.assertEqual(announcement['pair_id'], 'E')
        self.assertEqual(announcement['announcement_text'], '勘误：标本发现于 1912 年。')
        self.assertEqual(announcement['request_id'], 'pub-e')
        self.assertTrue(announcement['receipt_id'])
        self.assertEqual(self.view()['stage'], 'completion_pending')
        correction = self.play_correction()
        self.assertEqual((correction['start'], correction['end'], correction['actual_order']),
                         (2, 4, 2))
        self.assertEqual(correction['beats'], 2)
        self.assertEqual(correction['terminal_id'], 'hall-a')
        self.assertEqual(correction['playback_text'],
                         '更正刚才的介绍，标本发现于一九一二年。')
        view = self.view()
        self.assertEqual(view['stage'], 'completed')
        self.assertEqual(view['announcement_receipt'], announcement)
        self.assertEqual(view['playback_receipt'], correction)
        # 同号同参复领原执
        self.assertEqual(self.publish(), announcement)
        self.assertEqual(self.play_correction(), correction)

    def test_replay_different_request_id_blocked(self):
        self.publish()
        self.rejects('POST', '/correction-pairs/E/publish', 409, 'already_published',
                     request_id='other')
        self.play_correction()
        self.rejects('POST', '/correction-pairs/E/play', 409, 'already_played',
                     request_id='other', terminal_id='hall-a')

    def test_wrong_terminal_rejected_without_receipt(self):
        self.rejects('POST', '/correction-pairs/E/play', 409, 'wrong_terminal',
                     request_id='play-e', terminal_id='hall-b')
        self.assertIsNone(self.view()['playback_receipt'])

    def test_request_id_cross_pair_conflict(self):
        other = self.confirmed_performance('T')
        self.register(other, pair_id='ET', session_id='T')
        self.publish()
        self.rejects('POST', '/correction-pairs/ET/publish', 409, 'request_conflict',
                     request_id='pub-e')

    def test_correction_shares_actual_tape_with_normal_plays(self):
        self.publish()
        correction = self.play_correction()
        self.assertEqual((correction['start'], correction['end']), (2, 4))
        command = self.command('D', 'pause')
        silence = self.play(command['command_id'])
        self.assertEqual((silence['start'], silence['end'], silence['actual_order']), (4, 5, 3))
        report = self.report(silence)
        self.receive(report)
        self.confirm(report)
        closed = self.post('/sessions/S/close')
        orders = [entry['actual_order'] for entry in closed['summary']]
        self.assertEqual(orders, [1, 2, 3])
        correction_entry = next(entry for entry in closed['summary'] if 'pair_id' in entry)
        self.assertEqual(correction_entry['pair_id'], 'E')
        self.assertEqual(correction_entry['original_performance_id'],
                         self.played['performance_id'])
        self.assertEqual(correction_entry['announcement_receipt'], self.view()['announcement_receipt'])
        self.assertEqual(correction_entry['playback_receipt'], self.view()['playback_receipt'])

    def test_close_waits_for_both_first_executions(self):
        self.rejects('POST', '/sessions/S/close', 202, 'correction_pending')
        self.publish()
        self.rejects('POST', '/sessions/S/close', 202, 'correction_pending')
        self.play_correction()
        closed = self.post('/sessions/S/close')
        self.assertEqual(closed['status'], 'closed')
        # 复领在结场后仍可办
        self.assertEqual(self.play_correction(), self.view()['playback_receipt'])


class WithdrawalTests(CorrectionCase):
    def setUp(self):
        super().setUp()
        self.played = self.confirmed_performance()
        self.register(self.played)

    def test_withdraw_when_neither_public(self):
        receipt = self.withdraw()
        self.assertEqual(set(receipt), {'pair_id', 'request_id', 'receipt_id'})
        view = self.view()
        self.assertEqual(view['stage'], 'withdrawn')
        self.assertEqual(view['withdrawal_receipt'], receipt)
        self.assertEqual(self.withdraw(), receipt)
        self.rejects('POST', '/correction-pairs/E/publish', 409, 'pair_withdrawn',
                     request_id='pub-e')
        self.rejects('POST', '/correction-pairs/E/play', 409, 'pair_withdrawn',
                     request_id='play-e', terminal_id='hall-a')
        # 撤成不列勘误成品
        closed = self.post('/sessions/S/close')
        self.assertTrue(all('pair_id' not in entry for entry in closed['summary']))

    def test_any_public_blocks_withdrawal(self):
        self.publish()
        self.rejects('POST', '/correction-pairs/E/withdraw', 409, 'already_public',
                     request_id='withdraw-e')
        other = self.confirmed_performance('T')
        self.register(other, pair_id='ET', session_id='T')
        self.post('/correction-pairs/ET/play', request_id='play-t', terminal_id='hall-a')
        self.rejects('POST', '/correction-pairs/ET/withdraw', 409, 'already_public',
                     request_id='w-t')


class FaultTests(CorrectionCase):
    def setUp(self):
        super().setUp()
        self.played = self.confirmed_performance()

    def _db(self, name):
        return Path(self.directory) / name

    def test_publish_succeeds_with_terminal_db_down(self):
        self.register(self.played)
        with deny_database(self._db('playback.sqlite3')):
            announcement = self.publish()
            view = self.view()  # 终端库断开仍可查已公开公告
        self.assertEqual(view['announcement_receipt'], announcement)
        # 恢复后同号重投核回终端
        self.assertEqual(self.publish(), announcement)
        self.rejects('POST', '/correction-pairs/E/withdraw', 409, 'already_public',
                     request_id='withdraw-e')

    def test_play_succeeds_with_control_db_down_and_reconciles(self):
        self.register(self.played)
        with deny_database(self._db('control.sqlite3')):
            correction = self.play_correction()
        self.assertEqual((correction['start'], correction['end']), (2, 4))
        # 控台恢复前查单仍无补讲回执（查单不推进）
        self.assertIsNone(self.view()['playback_receipt'])
        reconciled = self.play_correction()
        self.assertEqual(reconciled, correction)
        self.assertEqual(self.view()['playback_receipt'], correction)

    def test_install_pending_when_terminal_down_then_resume(self):
        with deny_database(self._db('playback.sqlite3')):
            status, body = self.client.request('POST', '/correction-pairs',
                                               self.register_body(self.played))
        self.assertEqual(status, 202)
        self.assertEqual(self.view()['stage'], 'installing')
        installed = self.register(self.played)
        self.assertEqual(installed['pair_id'], 'E')
        self.assertEqual(self.view()['stage'], 'ready')

    def test_withdraw_saga_across_outage(self):
        self.register(self.played)
        with deny_database(self._db('playback.sqlite3')):
            status, body = self.client.request(
                'POST', '/correction-pairs/E/withdraw', {'request_id': 'withdraw-e'})
        self.assertEqual(status, 202)
        self.assertEqual(self.view()['stage'], 'withdraw_pending')
        # 迟到的刊发请求在待核期间挂起
        status, _ = self.client.request('POST', '/correction-pairs/E/publish',
                                        {'request_id': 'late'})
        self.assertEqual(status, 202)
        receipt = self.withdraw()
        self.assertEqual(self.view()['stage'], 'withdrawn')
        self.rejects('POST', '/correction-pairs/E/publish', 409, 'pair_withdrawn',
                     request_id='late')

    def test_lost_publish_reply_then_resume_after_reopen(self):
        self.register(self.played)
        with lose_success_reply('/correction-pairs/E/publish'):
            with self.assertRaises(RemoteDisconnected):
                self.publish()
        self.reopen()
        announcement = self.publish()
        self.assertEqual(self.view()['announcement_receipt'], announcement)

    def test_lost_play_reply_keeps_single_tape_span(self):
        self.register(self.played)
        with lose_success_reply('/correction-pairs/E/play'):
            with self.assertRaises(RemoteDisconnected):
                self.play_correction()
        self.reopen()
        correction = self.play_correction()
        self.assertEqual((correction['start'], correction['end'], correction['actual_order']),
                         (2, 4, 2))
        # 普通静默接在补讲之后，证明补讲只占拍一次
        command = self.command('D', 'pause')
        silence = self.play(command['command_id'])
        self.assertEqual((silence['start'], silence['end']), (4, 5))
