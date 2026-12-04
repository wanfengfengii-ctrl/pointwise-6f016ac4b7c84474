"""公告与补讲联办。

控台与终端各以自己原有业务库为准：勘误控台档案写入 control.sqlite3，
勘误终端档案写入 playback.sqlite3，两端经本机 HTTP 内部入口交换办理依据。
本端业务事实一旦提交即成立，对侧库不可读写只挂起交接，不回滚本端结果。
"""
import functools
import json
import sqlite3
from dataclasses import dataclass

from control.history import read_confirmed_receipts
from corrections.bus import SideUnavailable
from museum_storage import BusinessError, identifier, positive_integer
from playback.clock import assign_actual_span, latest_tape_position
from sessions.opening import get_session, require_active_session

PENDING_INSTALL = 'installation_pending'
PENDING_WITHDRAW = 'withdraw_pending'
SIDE_SUSPENDED = 'side_suspended'


def _fault_boundary(function):
    """公开入口：本端库临时停办（sqlite 故障）按 202 挂起，不当作 503。"""

    @functools.wraps(function)
    def wrapped(*args, **kwargs):
        try:
            return function(*args, **kwargs)
        except BusinessError:
            raise
        except sqlite3.Error as error:
            raise BusinessError(202, SIDE_SUSPENDED) from error

    return wrapped


def _require_text(value, code):
    if not isinstance(value, str) or not value.strip():
        raise BusinessError(400, code)
    if any(ord(char) < 32 for char in value):
        raise BusinessError(400, code)
    try:
        value.encode('utf-8')
    except UnicodeError as error:
        raise BusinessError(400, code) from error
    return value


def _pair_identity(pair):
    return {
        'pair_id': pair['pair_id'],
        'session_id': pair['session_id'],
        'original_performance_id': pair['original_performance_id'],
        'terminal_id': pair['terminal_id'],
    }


# ---------------------------------------------------------------------------
# 登记装妥
# ---------------------------------------------------------------------------

@_fault_boundary
def register_pair(admission, ledger, control, control_store, bus,
                  pair_id, session_id, original_performance_id,
                  announcement_text, playback_text, beats):
    pair_id = identifier(pair_id, 'invalid_pair_id')
    session_id = identifier(session_id, 'invalid_session_id')
    original_performance_id = identifier(original_performance_id, 'invalid_performance_id')
    announcement_text = _require_text(announcement_text, 'invalid_announcement_text')
    playback_text = _require_text(playback_text, 'invalid_playback_text')
    beats = positive_integer(beats, 'invalid_beats')

    session = get_session(admission.db, session_id)

    with control_store.transaction() as connection:
        existing = control_store.get_pair(connection, pair_id)
        if existing is not None:
            if existing['session_id'] != session_id:
                raise BusinessError(409, 'pair_scope_conflict')
            frozen = (
                existing['original_performance_id'], existing['announcement_text'],
                existing['playback_text'], existing['beats'],
            )
            if frozen != (original_performance_id, announcement_text, playback_text, beats):
                raise BusinessError(409, 'pair_conflict')
            pair = existing
            other = None
        else:
            other = control_store.pair_for_session(connection, session_id)
            pair = None

    if pair is None:
        if other is not None:
            raise BusinessError(409, 'pair_already_registered')
        require_active_session(session)
        new_pair = {
            'pair_id': pair_id,
            'session_id': session_id,
            'original_performance_id': original_performance_id,
            'terminal_id': session.terminal_id,
            'announcement_text': announcement_text,
            'playback_text': playback_text,
            'beats': beats,
        }
        # 原实播核对在终端库完成；库不可读写时登记仍落库，进入待装，恢复后再核。
        suspended = False
        try:
            _verify_original_performance(ledger, control, session_id, original_performance_id)
        except BusinessError as error:
            if error.status != 202:
                raise
            suspended = True
        with control_store.transaction() as connection:
            control_store.insert_pair(connection, new_pair)
        pair = new_pair
        if suspended:
            raise BusinessError(202, PENDING_INSTALL)

    installed = _ensure_terminal_install(control_store, bus, pair)
    if not installed:
        raise BusinessError(202, PENDING_INSTALL)
    return _pair_identity(pair)


def _verify_original_performance(ledger, control, session_id, performance_id):
    try:
        with ledger.db.connect() as connection:
            found = ledger.find_performance(connection, performance_id)
            if found is None:
                raise BusinessError(404, 'performance_not_found')
            if found[1]['session_id'] != session_id:
                raise BusinessError(409, 'pair_scope_conflict')
            report = ledger.report_for_performance(connection, performance_id)
    except sqlite3.Error as error:
        # 终端库临时停办：登记仍落库待装，恢复装妥时终端侧再核对原实播。
        raise BusinessError(202, SIDE_SUSPENDED) from error
    if report is None:
        raise BusinessError(409, 'original_performance_unconfirmed')
    confirmed = read_confirmed_receipts(control, session_id)
    if report[1]['report_id'] not in confirmed:
        raise BusinessError(409, 'original_performance_unconfirmed')


def _ensure_terminal_install(control_store, bus, pair):
    """驱动终端装妥；终端库不可读写则保留待装，返回 False。"""
    with control_store.transaction() as connection:
        current = control_store.get_pair(connection, pair['pair_id'])
        if current is not None and current['installed']:
            return True
    payload = {field: pair[field] for field in (
        'pair_id', 'session_id', 'original_performance_id', 'terminal_id',
        'announcement_text', 'playback_text', 'beats',
    )}
    try:
        bus.install(payload)
    except SideUnavailable:
        return False
    with control_store.transaction() as connection:
        control_store.mark_installed(connection, pair['pair_id'])
    return True


# ---------------------------------------------------------------------------
# 公告首执（控台）
# ---------------------------------------------------------------------------

@_fault_boundary
def publish_announcement(control_store, bus, pair_id, request_id):
    pair_id = identifier(pair_id, 'invalid_pair_id')
    request_id = identifier(request_id, 'invalid_request_id')
    with control_store.transaction() as connection:
        pair = control_store.get_pair(connection, pair_id)
        if pair is None:
            raise BusinessError(404, 'pair_not_found')
        stored_request = control_store.find_request(connection, 'publish', request_id)
        if stored_request is not None:
            if stored_request[0] != pair_id:
                raise BusinessError(409, 'request_conflict')
            existing = control_store.get_announcement(connection, pair_id)
            if existing is not None:
                return existing
        if control_store.get_withdrawal(connection, pair_id) is not None:
            raise BusinessError(409, 'pair_withdrawn')
        if _has_pending_withdraw(control_store, connection, pair_id):
            raise BusinessError(202, PENDING_WITHDRAW)
        if control_store.get_announcement(connection, pair_id) is not None:
            raise BusinessError(409, 'already_published')
        if not pair['installed']:
            raise BusinessError(202, PENDING_INSTALL)
        receipt = {
            'receipt_id': f'AR{control_store.next_announcement_number(connection)}',
            'pair_id': pair_id,
            'session_id': pair['session_id'],
            'original_performance_id': pair['original_performance_id'],
            'request_id': request_id,
            'announcement_text': pair['announcement_text'],
        }
        control_store.record_request(connection, 'publish', request_id, pair_id, {})
        control_store.add_announcement(connection, receipt)

    _safe_announce(bus, receipt)
    return receipt


def _safe_announce(bus, receipt):
    try:
        bus.announce(receipt)
    except SideUnavailable:
        # 公告业务事实已成立；对侧恢复后同号重投核回。
        return


# ---------------------------------------------------------------------------
# 补讲首执（终端）
# ---------------------------------------------------------------------------

@_fault_boundary
def play_correction(admission, playback_store, bus, pair_id, request_id, terminal_id):
    pair_id = identifier(pair_id, 'invalid_pair_id')
    request_id = identifier(request_id, 'invalid_request_id')
    terminal_id = identifier(terminal_id, 'invalid_terminal_id')

    # 所有跨端 HTTP 都在写事务之外完成，避免长事务与对端处理争锁。
    with playback_store.db.connect() as connection:
        install = playback_store.get_install(connection, pair_id)
        existing_play = playback_store.get_play(connection, pair_id)
        local_withdrawn = playback_store.get_withdrawal(connection, pair_id) is not None

    if install is None:
        try:
            fetched = bus.fetch_pair(pair_id)
        except SideUnavailable as error:
            raise BusinessError(202, PENDING_INSTALL) from error
        with playback_store.transaction() as connection:
            current = playback_store.get_install(connection, pair_id)
            if current is None:
                playback_store.insert_install(connection, fetched)
            install = playback_store.get_install(connection, pair_id)

    if terminal_id != install['terminal_id']:
        raise BusinessError(409, 'wrong_terminal')
    if local_withdrawn:
        raise BusinessError(409, 'pair_withdrawn')

    if existing_play is not None:
        if existing_play['request_id'] != request_id:
            raise BusinessError(409, 'already_played')
        _safe_deliver_play(bus, existing_play)
        return existing_play

    try:
        control_state = bus.fetch_pair(pair_id)
    except SideUnavailable:
        control_state = None
    if control_state is not None:
        if control_state.get('withdrawn'):
            raise BusinessError(409, 'pair_withdrawn')
        if control_state.get('withdraw_pending'):
            raise BusinessError(202, PENDING_WITHDRAW)

    session = get_session(admission.db, install['session_id'])
    require_active_session(session)

    with playback_store.transaction() as connection:
        # 事务内复查，挡住并发首执与并发撤办。
        if playback_store.get_withdrawal(connection, pair_id) is not None:
            raise BusinessError(409, 'pair_withdrawn')
        raced = playback_store.get_play(connection, pair_id)
        if raced is not None:
            if raced['request_id'] != request_id:
                raise BusinessError(409, 'already_played')
            _safe_deliver_play(bus, raced)
            return raced
        normal_last = _latest_normal_performance(connection, install['session_id'])
        correction_last = playback_store.latest_play(connection, install['session_id'])
        span = assign_actual_span(
            latest_tape_position(normal_last, correction_last), install['beats']
        )
        receipt = {
            'receipt_id': f'CP{playback_store.next_play_number(connection)}',
            'pair_id': pair_id,
            'session_id': install['session_id'],
            'original_performance_id': install['original_performance_id'],
            'request_id': request_id,
            'terminal_id': install['terminal_id'],
            'playback_text': install['playback_text'],
            'beats': install['beats'],
            'start': span.start,
            'end': span.end,
            'actual_order': span.actual_order,
        }
        playback_store.insert_play(connection, receipt)

    _safe_deliver_play(bus, receipt)
    return receipt


def _safe_deliver_play(bus, receipt):
    try:
        bus.deliver_play(receipt)
    except SideUnavailable:
        # 补讲业务事实已成立；对侧恢复后同号重投核回。
        return


def _latest_normal_performance(connection, session_id):
    # 普通实播与勘误补讲同库，在当前写事务内读取普通事件表，避免二次连接争锁。
    row = connection.execute('''
        SELECT payload FROM events
        WHERE session_id = ? AND kind = 'performed'
        ORDER BY seq DESC LIMIT 1
    ''', (session_id,)).fetchone()
    if row is None:
        return None
    return json.loads(row['payload'])


# ---------------------------------------------------------------------------
# 撤办
# ---------------------------------------------------------------------------

def _has_pending_withdraw(control_store, connection, pair_id):
    row = connection.execute('''
        SELECT 1 FROM correction_requests
        WHERE action = 'withdraw' AND pair_id = ?
        AND pair_id NOT IN (SELECT pair_id FROM correction_withdrawals)
        LIMIT 1
    ''', (pair_id,)).fetchone()
    return row is not None


@_fault_boundary
def withdraw_pair(control_store, bus, pair_id, request_id):
    pair_id = identifier(pair_id, 'invalid_pair_id')
    request_id = identifier(request_id, 'invalid_request_id')
    with control_store.transaction() as connection:
        pair = control_store.get_pair(connection, pair_id)
        if pair is None:
            raise BusinessError(404, 'pair_not_found')
        stored_request = control_store.find_request(connection, 'withdraw', request_id)
        if stored_request is not None:
            if stored_request[0] != pair_id:
                raise BusinessError(409, 'request_conflict')
            done = control_store.get_withdrawal(connection, pair_id)
            if done is not None:
                return done
        else:
            if control_store.get_withdrawal(connection, pair_id) is not None:
                raise BusinessError(409, 'pair_withdrawn')
            if (control_store.get_announcement(connection, pair_id) is not None
                    or control_store.get_playback_view(connection, pair_id) is not None):
                raise BusinessError(409, 'already_public')
            if not pair['installed']:
                raise BusinessError(202, PENDING_INSTALL)
            control_store.record_request(connection, 'withdraw', request_id, pair_id, {})

    try:
        bus.withdraw(pair_id, request_id)
    except SideUnavailable:
        raise BusinessError(202, PENDING_WITHDRAW)

    with control_store.transaction() as connection:
        done = control_store.get_withdrawal(connection, pair_id)
        if done is not None:
            return done
        receipt = {
            'receipt_id': f'WR{control_store.next_withdrawal_number(connection)}',
            'pair_id': pair_id,
            'request_id': request_id,
        }
        control_store.add_withdrawal(connection, receipt)
        return receipt


# ---------------------------------------------------------------------------
# 查单（只读控台已核实内容）
# ---------------------------------------------------------------------------

@_fault_boundary
def get_pair_view(control_store, pair_id):
    pair_id = identifier(pair_id, 'invalid_pair_id')
    with control_store.db.connect() as connection:
        pair = control_store.get_pair(connection, pair_id)
        if pair is None:
            raise BusinessError(404, 'pair_not_found')
        announcement = control_store.get_announcement(connection, pair_id)
        playback_view = control_store.get_playback_view(connection, pair_id)
        withdrawal = control_store.get_withdrawal(connection, pair_id)
        pending_withdraw = _has_pending_withdraw(control_store, connection, pair_id)

    verified = sum(item is not None for item in (announcement, playback_view))
    if withdrawal is not None:
        stage = 'withdrawn'
    elif pending_withdraw:
        stage = 'withdraw_pending' if verified == 0 else (
            'completed' if verified == 2 else 'completion_pending'
        )
    elif not pair['installed']:
        stage = 'installing'
    elif verified == 0:
        stage = 'ready'
    elif verified == 1:
        stage = 'completion_pending'
    else:
        stage = 'completed'

    return {
        'pair_id': pair['pair_id'],
        'session_id': pair['session_id'],
        'original_performance_id': pair['original_performance_id'],
        'terminal_id': pair['terminal_id'],
        'stage': stage,
        'announcement_receipt': announcement,
        'playback_receipt': playback_view,
        'withdrawal_receipt': withdrawal,
    }


# ---------------------------------------------------------------------------
# 终端内部 HTTP 入口（不经 202 故障边界，sqlite 故障照常 503）
# ---------------------------------------------------------------------------

def terminal_install(playback_store, pair, ledger=None):
    required = {
        'pair_id', 'session_id', 'original_performance_id', 'terminal_id',
        'announcement_text', 'playback_text', 'beats',
    }
    if not isinstance(pair, dict) or pair.keys() != required:
        raise BusinessError(400, 'invalid_pair')
    for field in ('pair_id', 'session_id', 'original_performance_id', 'terminal_id'):
        identifier(pair[field], 'invalid_pair')
    _require_text(pair['announcement_text'], 'invalid_pair')
    _require_text(pair['playback_text'], 'invalid_pair')
    positive_integer(pair['beats'], 'invalid_pair')
    with playback_store.transaction() as connection:
        existing = playback_store.get_install(connection, pair['pair_id'])
        if existing is not None:
            if any(existing[field] != pair[field] for field in required):
                raise BusinessError(409, 'pair_conflict')
            return existing
        if ledger is not None:
            # 恢复连通装妥时，在终端原库核对原实播归属（同一写事务内）。
            found = ledger.find_performance(connection, pair['original_performance_id'])
            if found is None:
                raise BusinessError(404, 'performance_not_found')
            if found[1]['session_id'] != pair['session_id']:
                raise BusinessError(409, 'pair_scope_conflict')
        playback_store.insert_install(connection, pair)
        return dict(pair)


def terminal_announce(playback_store, receipt):
    pair_id = _receipt_identity(receipt, {'receipt_id', 'pair_id', 'session_id',
                                          'original_performance_id', 'request_id',
                                          'announcement_text'})
    with playback_store.transaction() as connection:
        install = playback_store.get_install(connection, pair_id)
        if install is None:
            raise BusinessError(404, 'pair_not_found')
        if playback_store.get_withdrawal(connection, pair_id) is not None:
            raise BusinessError(409, 'already_public')
        existing = playback_store.get_announcement_view(connection, pair_id)
        if existing is not None:
            return existing
        if (receipt['session_id'] != install['session_id']
                or receipt['original_performance_id'] != install['original_performance_id']
                or receipt['announcement_text'] != install['announcement_text']):
            raise BusinessError(409, 'pair_conflict')
        playback_store.insert_announcement_view(connection, receipt)
        return dict(receipt)


def terminal_withdraw(playback_store, pair_id, request_id):
    pair_id = identifier(pair_id, 'invalid_pair_id')
    request_id = identifier(request_id, 'invalid_request_id')
    with playback_store.transaction() as connection:
        install = playback_store.get_install(connection, pair_id)
        if install is None:
            raise BusinessError(404, 'pair_not_found')
        existing = playback_store.get_withdrawal(connection, pair_id)
        if existing is not None:
            return existing
        if (playback_store.get_play(connection, pair_id) is not None
                or playback_store.get_announcement_view(connection, pair_id) is not None):
            raise BusinessError(409, 'already_public')
        playback_store.insert_withdrawal(connection, pair_id, request_id)
        return {'pair_id': pair_id, 'request_id': request_id}


# ---------------------------------------------------------------------------
# 控台内部 HTTP 入口
# ---------------------------------------------------------------------------

def control_receive_play(control_store, receipt):
    required = {
        'receipt_id', 'pair_id', 'session_id', 'original_performance_id', 'request_id',
        'terminal_id', 'playback_text', 'beats', 'start', 'end', 'actual_order',
    }
    pair_id = _receipt_identity(receipt, required)
    with control_store.transaction() as connection:
        pair = control_store.get_pair(connection, pair_id)
        if pair is None:
            raise BusinessError(404, 'pair_not_found')
        if (receipt['session_id'] != pair['session_id']
                or receipt['original_performance_id'] != pair['original_performance_id']
                or receipt['terminal_id'] != pair['terminal_id']
                or receipt['playback_text'] != pair['playback_text']
                or receipt['beats'] != pair['beats']):
            raise BusinessError(409, 'pair_scope_conflict')
        if control_store.get_withdrawal(connection, pair_id) is not None:
            raise BusinessError(409, 'already_public')
        if _has_pending_withdraw(control_store, connection, pair_id):
            raise BusinessError(409, 'already_public')
        existing = control_store.get_playback_view(connection, pair_id)
        if existing is not None:
            return existing
        control_store.add_playback_view(connection, receipt)
        return dict(receipt)


def control_fetch_pair(control_store, pair_id):
    pair_id = identifier(pair_id, 'invalid_pair_id')
    with control_store.db.connect() as connection:
        pair = control_store.get_pair(connection, pair_id)
        if pair is None:
            raise BusinessError(404, 'pair_not_found')
        return {
            **dict(pair),
            'withdrawn': control_store.get_withdrawal(connection, pair_id) is not None,
            'withdraw_pending': _has_pending_withdraw(control_store, connection, pair_id),
            'announced': control_store.get_announcement(connection, pair_id) is not None,
            'played': control_store.get_playback_view(connection, pair_id) is not None,
        }


def _receipt_identity(receipt, required):
    if not isinstance(receipt, dict) or receipt.keys() != required:
        raise BusinessError(400, 'invalid_receipt')
    pair_id = receipt['pair_id']
    identifier(pair_id, 'invalid_receipt')
    return pair_id


# ---------------------------------------------------------------------------
# 结场核对
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class CorrectionObligation:
    pair_id: str
    stage: str
    correction_entry: dict | None


def open_obligations(control_store, session_id):
    """返回该场已登记勘误的结场口径；撤成的单不产生成品。"""
    with control_store.db.connect() as connection:
        pair = control_store.pair_for_session(connection, session_id)
        if pair is None:
            return None
        pair_id = pair['pair_id']
        withdrawal = control_store.get_withdrawal(connection, pair_id)
        if withdrawal is not None:
            return None
        announcement = control_store.get_announcement(connection, pair_id)
        playback_view = control_store.get_playback_view(connection, pair_id)
        if announcement is None or playback_view is None:
            return CorrectionObligation(pair_id, 'pending', None)
        entry = {
            'start': playback_view['start'],
            'end': playback_view['end'],
            'actual_order': playback_view['actual_order'],
            'pair_id': pair_id,
            'original_performance_id': pair['original_performance_id'],
            'announcement_receipt': announcement,
            'playback_receipt': playback_view,
        }
        return CorrectionObligation(pair_id, 'completed', entry)
