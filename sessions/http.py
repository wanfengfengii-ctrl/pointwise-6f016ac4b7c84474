import argparse
import json
import sqlite3
from dataclasses import asdict, dataclass
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable
from urllib.parse import unquote, urlsplit

from control.confirmations import confirm_report
from control.dispatch import send_command
from control.reports import receive_report
from control.store import ControlStore
from corrections import service as corrections
from corrections.bus import CorrectionBus
from corrections.control_store import CorrectionControlStore
from corrections.playback_store import CorrectionPlaybackStore
from handover.readback import read_handover
from handover.signing import issue_handover
from handover.store import HandoverArchive
from museum_storage import BusinessError, SQLiteFile, encode
from playback.history import PlaybackLedger
from playback.performances import perform_command
from playback.reports import get_sent_report, send_report
from scripts.catalog import ScriptCatalog
from scripts.proofs import create_proof
from scripts.revisions import get_revision, register_revision
from sessions.closing import close_session
from sessions.opening import SessionAdmission, get_session, initialize_sessions, open_session
from sessions.terminals import TerminalRegistry


@dataclass
class MuseumRuntime:
    catalog: ScriptCatalog
    terminals: TerminalRegistry
    admission: SessionAdmission
    control: ControlStore
    playback: PlaybackLedger
    archive: HandoverArchive
    correction_control: CorrectionControlStore
    correction_playback: CorrectionPlaybackStore
    bus: CorrectionBus
    checkpoint: Callable[[str, str], None] | None = None

    def notify(self, point, key):
        if self.checkpoint is not None:
            self.checkpoint(point, key)


def initialize_runtime(data_dir, terminal_ids=('hall-a',), *, checkpoint=None):
    directory = Path(data_dir)
    directory.mkdir(parents=True, exist_ok=True)
    catalog = ScriptCatalog(directory / 'scripts.sqlite3')
    catalog.initialize()
    session_path = directory / 'sessions.sqlite3'
    terminals = TerminalRegistry(session_path)
    terminals.initialize(terminal_ids)
    sessions = SQLiteFile(session_path)
    initialize_sessions(sessions)
    control = ControlStore(directory / 'control.sqlite3')
    control.initialize()
    playback = PlaybackLedger(directory / 'playback.sqlite3')
    playback.initialize()
    archive = HandoverArchive(directory / 'handovers.sqlite3')
    archive.initialize()
    correction_control = CorrectionControlStore(control.db)
    correction_control.initialize()
    correction_playback = CorrectionPlaybackStore(playback.db)
    correction_playback.initialize()
    bus = CorrectionBus('http://127.0.0.1:0')
    return MuseumRuntime(
        catalog, terminals, SessionAdmission(sessions), control, playback, archive,
        correction_control, correction_playback, bus, checkpoint,
    )


class MuseumRequestHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        self._handle(self._post, with_body=True)

    def do_GET(self):
        self._handle(self._get)

    def _handle(self, route, *, with_body=False):
        try:
            try:
                path = urlsplit(self.path).path
                parts = [unquote(part, errors='strict') for part in path[1:].split('/')]
            except ValueError as error:
                raise BusinessError(400, 'invalid_path') from error
            data = route(parts, self._body()) if with_body else route(parts)
        except BusinessError as error:
            self._respond(error.status, {'error': error.code})
        except sqlite3.Error as error:
            self.log_error('SQLite operation failed: %s', type(error).__name__)
            self._respond(503, {'error': 'storage_failure'})
        else:
            self._respond(200, data)

    def _body(self):
        try:
            length = int(self.headers.get('Content-Length', ''))
            if not 0 < length <= 1_048_576:
                raise ValueError('invalid body length')
            data = json.loads(self.rfile.read(length).decode('utf-8'))
        except (UnicodeError, ValueError, RecursionError) as error:
            raise BusinessError(400, 'invalid_json') from error
        if not isinstance(data, dict):
            raise BusinessError(400, 'invalid_json')
        return data

    def _respond(self, status, data):
        payload = encode(data).encode('utf-8')
        try:
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
        except (BrokenPipeError, ConnectionResetError):
            return

    def _get(self, parts):
        runtime = self.server.runtime
        match parts:
            case ['revisions', revision_id]:
                return get_revision(runtime.catalog, revision_id).to_dict()
            case ['sessions', session_id]:
                return get_session(runtime.admission.db, session_id).to_dict()
            case ['handovers', handover_id]:
                return read_handover(runtime.archive, handover_id)
            case ['correction-pairs', pair_id]:
                return corrections.get_pair_view(runtime.correction_control, pair_id)
            case _:
                raise BusinessError(404, 'route_not_found')

    def _post(self, parts, body):
        runtime = self.server.runtime
        admission = runtime.admission
        session_id = body.get('session_id')
        match parts:
            case ['revisions']:
                return register_revision(
                    runtime.catalog, body.get('script_id'), body.get('revision_id'), body.get('segments')
                ).to_dict()
            case ['proofs']:
                return create_proof(runtime.catalog, body.get('revision_id'), body.get('window')).to_dict()
            case ['sessions']:
                return open_session(
                    admission.db, runtime.catalog, runtime.terminals,
                    session_id, body.get('proof_id'), body.get('terminal_id'),
                ).to_dict()
            case ['commands']:
                return asdict(send_command(
                    admission, runtime.control, session_id, body.get('segment_id'), body.get('request_id'),
                ))
            case ['plays']:
                return asdict(perform_command(
                    admission, runtime.control, runtime.playback,
                    session_id, body.get('terminal_id'), body.get('command_id'), runtime.notify,
                    correction_ledger=runtime.correction_playback,
                ))
            case ['reports']:
                return asdict(send_report(runtime.playback, body.get('performance_id')))
            case ['report-receipts']:
                lookup = partial(get_sent_report, runtime.playback)
                return asdict(receive_report(admission.db, runtime.control, lookup, session_id, body.get('report')))
            case ['confirmations']:
                return asdict(confirm_report(runtime.control, session_id, body.get('report_id')))
            case ['handovers']:
                return issue_handover(
                    admission.db, runtime.control, runtime.playback, runtime.archive,
                    session_id, body.get('handover_id'), runtime.notify,
                )
            case ['sessions', closing_id, 'close']:
                return close_session(
                    admission, runtime.control, runtime.playback, closing_id,
                    correction_store=runtime.correction_control,
                ).to_dict()
            case ['correction-pairs']:
                return corrections.register_pair(
                    admission, runtime.playback, runtime.control, runtime.correction_control,
                    runtime.bus, body.get('pair_id'), session_id,
                    body.get('original_performance_id'), body.get('announcement_text'),
                    body.get('playback_text'), body.get('beats'),
                )
            case ['correction-pairs', pair_id, 'publish']:
                return corrections.publish_announcement(
                    runtime.correction_control, runtime.bus, pair_id, body.get('request_id'),
                )
            case ['correction-pairs', pair_id, 'play']:
                return corrections.play_correction(
                    admission, runtime.correction_playback, runtime.bus,
                    pair_id, body.get('request_id'), body.get('terminal_id'),
                )
            case ['correction-pairs', pair_id, 'withdraw']:
                return corrections.withdraw_pair(
                    runtime.correction_control, runtime.bus, pair_id, body.get('request_id'),
                )
            case ['internal', 'correction-pairs', 'install']:
                return corrections.terminal_install(
                    runtime.correction_playback, body, ledger=runtime.playback,
                )
            case ['internal', 'correction-pairs', 'announce']:
                return corrections.terminal_announce(runtime.correction_playback, body)
            case ['internal', 'correction-pairs', 'play']:
                return corrections.control_receive_play(runtime.correction_control, body)
            case ['internal', 'correction-pairs', 'withdraw']:
                return corrections.terminal_withdraw(
                    runtime.correction_playback, body.get('pair_id'), body.get('request_id'),
                )
            case ['internal', 'correction-pairs', 'fetch']:
                return corrections.control_fetch_pair(runtime.correction_control, body.get('pair_id'))
            case _:
                raise BusinessError(404, 'route_not_found')

    def log_request(self, code='-', size='-'):
        pass


class MuseumHTTPServer(ThreadingHTTPServer):
    def __init__(self, port, runtime):
        self.runtime = runtime
        super().__init__(('127.0.0.1', port), MuseumRequestHandler)
        runtime.bus.base_url = f'http://127.0.0.1:{self.server_port}'


def serve(runtime, port=8080):
    return MuseumHTTPServer(port, runtime)


def main():
    parser = argparse.ArgumentParser(description='社区科学馆讲解服务')
    parser.add_argument('--data-dir', required=True)
    parser.add_argument('--port', type=int, default=8080)
    parser.add_argument('--terminal', action='append')
    args = parser.parse_args()
    runtime = initialize_runtime(args.data_dir, args.terminal or ('hall-a',))
    with serve(runtime, args.port) as server:
        print(f'Listening on http://127.0.0.1:{server.server_port}', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            return


if __name__ == '__main__':
    main()
