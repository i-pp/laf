# KISS Open License Version 1.0 (KOL-v1)
#
# SPDX-FileCopyrightText: 2026 I-plusplus Inc.
# SPDX-License-Identifier: LicenseRef-KOL-v1
#
# Copyright remains with its respective holders; original copyright and attribution notices must be preserved.
# Contributors may add copyright notices for their own original modifications.
# Distributed modifications must be identified as required by Section 4(c) of KOL-v1.
#
# Use, modification, distribution, and incorporation into commercial or proprietary software are permitted
# without license fees or source disclosure, subject to all terms of the complete KOL-v1 license.
#
# Contributors grant the patent permissions stated in KOL-v1. Outputs are not covered merely because a
# KOL-licensed tool produced them; embedded licensed material remains subject to applicable license terms.
#
# THIS SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OR LIABILITY TO THE EXTENT PERMITTED BY APPLICABLE LAW.
#
# This header is a summary, not a separate license or an amendment to KOL-v1. See the accompanying LICENSE file.
#
# Added 2026-12-05: exercise the first-roundtrip launcher in source isolation.
# Modified 2026-12-11: verify all three bindings through the existing integrated launcher.
"""Real stdio and Unix sockets; synthetic SDK metadata, Router and native peer."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
import hashlib
from http.server import BaseHTTPRequestHandler
import json
import os
from pathlib import Path
import select
import selectors
from socketserver import UnixStreamServer
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

from source_test_isolation import require_isolated

require_isolated()
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'runtime/private_codex/src'))
from codex_host import HostGateway
from daemon import Daemon
from test_codex_catalog_effort import FakeOwned, Peer

QUESTION = 'Synthetic question for the already open ChatGPT session'
ANSWER = 'Synthetic ChatGPT reply'
ROUTER_MODEL = 'synthetic-router'
ROUTER_JOB = 'a' * 32
ROUTER_REPLY = 'Synthetic local Router reply'
SLOT = {
    'task_id': '10000000-0000-4000-8000-000000000001',
    'request_id': '10000000-0000-4000-8000-000000000002',
    'request_sha256': hashlib.sha256(QUESTION.encode()).hexdigest(),
}
SELECTOR = {'selector': 'registered'}


class FirstRoundtrip(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='laf-first-roundtrip-', dir='/tmp')
        self.addCleanup(temp.cleanup)
        self.parent = Path(temp.name)
        self.prefix = self.parent / 'new-prefix'
        self.project = self.prefix / 'runtime/private_codex'
        self.runtime = self.project / '.runtime/main'
        self.marker = self.runtime / 'unconfigured-backends.json'
        self.config = self.prefix / 'plugin.json'
        self.native = self.parent / 'codex'
        self.native.write_bytes(b'\x7fELFnon-executable synthetic Codex fixture')
        self.native.chmod(0o500)
        self.native_hash = hashlib.sha256(self.native.read_bytes()).hexdigest()
        self.sdk = self.parent / 'fixture-python'
        # The runtime is stdlib-only. Simulate only the SDK version lookup and
        # execute the deployed CLI itself, including its real stdio lifecycle.
        self.sdk.write_text(f'#!{sys.executable}\n'
            'from importlib import metadata\n'
            'import runpy, sys\n'
            'version = metadata.version\n'
            "metadata.version = lambda name: '1.30.0' if name == 'mcp' else version(name)\n"
            'sys.argv = sys.argv[2:]\n'
            "runpy.run_path(sys.argv[0], run_name='__main__')\n")
        self.sdk.chmod(0o500)
        self.boot = [sys.executable, '-B', str(ROOT / 'runtime/integration/laf_bootstrap.py')]
        self.prepare_args = [
            'prepare', '--prefix', str(self.prefix), '--first-roundtrip', '--sdk-python', str(self.sdk),
            '--native', str(self.native), '--sha256', self.native_hash, '--model', 'offline-model',
            '--task-id', SLOT['task_id'], '--request-id', SLOT['request_id'],
            '--request-sha256', SLOT['request_sha256'],
        ]

    def command(self, command):
        return subprocess.run(command, cwd=self.parent, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=15)

    def output(self, command):
        result = self.command(command)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def launcher(self, config=None):
        return [sys.executable, '-B', str(self.prefix / 'launcher.py'), '--config', str(config or self.config)]

    def prepare(self):
        prepared = self.output(self.boot + self.prepare_args)
        self.assertEqual(prepared['profile'], 'first-roundtrip')
        self.assertEqual(prepared['status'], 'prepared')
        self.assertFalse(prepared['services_started'])
        self.assertFalse(prepared['network_used'])
        self.assertFalse(prepared['execution_ready'])

    @contextmanager
    def frontend(self):
        with subprocess.Popen(self.launcher(), cwd=self.parent, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as child:
            identifier = 0

            def rpc(method, params=None, *, notification=False):
                nonlocal identifier
                message = {'jsonrpc': '2.0', 'method': method, 'params': params or {}}
                identifier += 1
                if not notification:
                    message['id'] = identifier
                child.stdin.write(json.dumps(message) + '\n')
                child.stdin.flush()
                if notification:
                    return None
                self.assertTrue(select.select([child.stdout], [], [], 6)[0], 'Timed out waiting for stdio')
                response = json.loads(child.stdout.readline())
                self.assertEqual(response['id'], identifier)
                return response

            try:
                initialized = rpc('initialize', {'protocolVersion': '2025-11-25', 'capabilities': {},
                                                  'clientInfo': {'name': 'fixture', 'version': '1'}})
                self.assertEqual(initialized['result']['serverInfo']['version'], '0.1.0')
                rpc('notifications/initialized', notification=True)
                yield rpc
            finally:
                child.stdin.close()
                try:
                    child.wait(timeout=6)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait(timeout=3)
                    raise
            self.assertEqual(child.returncode, 0, child.stderr.read())

    def call(self, rpc, tool, **arguments):
        return rpc('tools/call', {'name': tool, 'arguments': arguments})

    def data(self, rpc, tool, **arguments):
        response = self.call(rpc, tool, **arguments)
        self.assertIn('result', response, response)
        return response['result']['structuredContent']['data']

    @contextmanager
    def owner_socket(self, gateway):
        # /run is a private tmpfs verified by require_isolated().
        (Path('/run/user') / str(os.getuid())).mkdir(mode=0o700, parents=True, exist_ok=True)
        daemon = Daemon.__new__(Daemon)
        daemon.root, daemon.clients = self.runtime, {}
        daemon.allow_codex_pipeline, daemon.pipeline = True, gateway
        stop = threading.Event()
        with selectors.DefaultSelector() as selector:
            daemon.selector = selector
            daemon.bind()
            with daemon.listener, ThreadPoolExecutor(max_workers=1) as worker:
                def serve():
                    while not stop.is_set():
                        for key, events in selector.select(0.05):
                            daemon.io(key, events)

                active = worker.submit(serve)
                try:
                    yield daemon.socket_path
                finally:
                    stop.set()
                    active.result(timeout=4)
                    for client in list(daemon.clients):
                        daemon.close_client(client)
                    daemon.socket_path.unlink()

    def test_one_config_and_refused_preparation_leave_no_runtime(self):
        result = self.output(self.boot + self.prepare_args + ['--dry-run'])
        self.assertEqual(result['status'], 'planned')
        self.assertFalse(self.prefix.exists())
        wrong_hash = ['0' * 64 if arg == self.native_hash else arg for arg in self.prepare_args]
        for invalid in (wrong_hash, self.prepare_args + ['--model', 'other'], self.prepare_args + ['--router-setup', '/no-router']):
            self.assertEqual(self.command(self.boot + invalid).returncode, 1)
            self.assertFalse(self.prefix.exists())
        self.prepare()
        config = self.config.read_bytes()
        self.assertEqual(set(json.loads(config)),
                         {'schema', 'profile', 'sdk_python', 'runtime', 'runtime_project_root', 'runtime_source_root'})
        self.assertEqual(self.output(self.launcher() + ['--check'])['profile'], 'first-roundtrip')
        checked = self.output(self.boot + ['doctor', '--prefix', str(self.prefix)])
        self.assertEqual(checked['bindings']['mailbox'], 'configured_not_probed')
        self.assertEqual(checked['bindings']['codex'], 'configured_not_probed')
        self.assertEqual(set(checked['unconfigured_backends']), {'orchestrator', 'mailbox_grants', 'experiments', 'router'})
        state = json.loads(self.marker.read_bytes())
        self.assertEqual(state['scheduler']['profile'], 'legacy-single')
        policy = state['codex']['policy']
        self.assertEqual((policy['concurrency'], policy['max_threads'], policy['max_tasks']), (1, 1, 1))
        self.assertEqual(state['mailbox'], SLOT)
        before = self.marker.read_bytes()
        self.assertEqual(self.command(self.boot + self.prepare_args).returncode, 1)
        self.assertEqual(self.config.read_bytes(), config)
        self.assertEqual(self.marker.read_bytes(), before)
        command = self.output(self.boot + ['daemon-command', '--prefix', str(self.prefix)])
        self.assertEqual(command['command'][-2:], ['--allow-codex-pipeline', 'daemon'])
        self.assertFalse(command['services_started'])
        self.assertFalse(list(self.runtime.glob('*.sqlite*')))

    def test_both_roundtrips_and_durable_replay_through_the_launcher(self):
        self.exercise_roundtrips()

    def test_integrated_launcher_combines_all_three_bindings(self):
        with self.router_socket() as (endpoint, calls):
            self.prepare_integrated(endpoint)
            self.assertEqual(calls, [])
            self.exercise_roundtrips(router_calls=calls)

    def prepare_integrated(self, endpoint):
        prepared = self.output(self.boot + ['prepare', '--prefix', str(self.prefix),
            '--sdk-python', str(self.sdk), '--single-ordinary-slot'])
        self.assertFalse(prepared['services_started'])
        original_config = self.config.read_bytes()
        boot = [sys.executable, '-B', str(self.prefix / 'runtime/integration/laf_bootstrap.py')]
        for action in (
            ['configure-router', '--socket', str(endpoint), '--model', ROUTER_MODEL],
            ['configure-codex', '--native', str(self.native), '--sha256', self.native_hash,
             '--workspace', str(self.prefix / 'workspace'), '--model', 'offline-model'],
            ['configure-mailbox', '--task-id', SLOT['task_id'], '--request-id', SLOT['request_id'],
             '--request-sha256', SLOT['request_sha256']],
        ):
            command = boot + action + ['--prefix', str(self.prefix)]
            before = self.marker.read_bytes()
            self.assertEqual(self.output(command + ['--dry-run'])['status'], 'planned')
            self.assertEqual(self.marker.read_bytes(), before)
            applied = self.output(command)
            self.assertEqual(applied['status'], 'configured')
            for key in ('services_started', 'network_used', 'execution_ready'):
                self.assertFalse(applied[key])
        self.assertEqual(self.config.read_bytes(), original_config)
        checked = self.output(boot + ['doctor', '--prefix', str(self.prefix)])
        for binding in ('router', 'codex', 'mailbox'):
            self.assertEqual(checked['bindings'][binding], 'configured_not_probed')
        state = json.loads(self.marker.read_bytes())
        self.assertEqual(set(state['unconfigured']), {'orchestrator', 'mailbox_grants', 'experiments'})
        self.assertEqual(state['scheduler']['profile'], 'legacy-single')
        self.assertEqual(state['codex']['policy']['concurrency'], 1)
        self.assertEqual(self.output(self.launcher() + ['--check'])['profile'], 'integrated-32')

    @contextmanager
    def router_socket(self):
        owner = self.parent / 'router'
        owner.mkdir(mode=0o700)
        path = owner / 'service.sock'
        calls = []

        class FixtureHandler(BaseHTTPRequestHandler):
            def log_message(self, _format, *args):
                pass

            def reply(self, status, payload):
                body = json.dumps(payload).encode('utf-8')
                self.send_response(status)
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                calls.append((self.command, self.path, None))
                if self.path == '/v1/models':
                    self.reply(200, {'models': [ROUTER_MODEL, 'not-allowed'], 'context_limit': 8192,
                                     'max_output_tokens': 1024, 'max_large_models_loaded': 1})
                elif self.path == '/v1/jobs/' + ROUTER_JOB:
                    self.reply(200, {'id': ROUTER_JOB, 'model': ROUTER_MODEL, 'status': 'completed',
                                     'result': {'content': ROUTER_REPLY}})
                else:
                    self.reply(400, {'error': 'Unexpected fixture route'})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                calls.append((self.command, self.path, body))
                if self.path == '/v1/jobs' and body['model'] == ROUTER_MODEL:
                    self.reply(202, {'id': ROUTER_JOB, 'status': 'queued'})
                else:
                    self.reply(400, {'error': 'Unexpected fixture job'})

        with UnixStreamServer(str(path), FixtureHandler) as server, ThreadPoolExecutor(max_workers=1) as worker:
            path.chmod(0o600)
            ready = worker.submit(server.serve_forever, poll_interval=0.02)
            try:
                yield path, calls
            finally:
                server.shutdown()
                ready.result(timeout=4)

    def check_integrated_catalog(self, catalog):
        from types import SimpleNamespace

        paths = [str(ROOT / 'runtime/integration'), str(ROOT / 'runtime/public_laf/mcp/src')]
        with patch.object(sys, 'path', paths + sys.path):
            from laf_acceptance import check_catalog
            from laf_shared_tools import CompositeSharedTools
            from legacy_tool_adapter import SERVER_INFO, tool_definitions

        expected = CompositeSharedTools(SimpleNamespace(
            tools=tool_definitions(chat_mailbox=True, codex_pipeline=True, experiments=True,
                                   fixed_mailbox_discovery=True),
            call_tool=lambda *args: None, audit=None), SimpleNamespace(call=lambda *args: None),
            server_info=SERVER_INFO).tools
        check_catalog(catalog['tools'], expected, '0.1.0', catalog.get('nextCursor'))

    def exercise_roundtrips(self, *, router_calls=None):
        if router_calls is None:
            self.prepare()
        peer = Peer(str(self.prefix / 'workspace'))
        with patch.object(HostGateway, 'require_host'), closing(HostGateway(
            self.runtime, str(self.native), self.project, lambda: False,
            transport_factory=lambda _: FakeOwned(peer),
        )) as gateway:
            with self.owner_socket(gateway) as endpoint, self.frontend() as chat, self.frontend() as codex:
                catalog = chat('tools/list')['result']
                if router_calls is None:
                    self.assertEqual({tool['name'] for tool in catalog['tools']}, {
                        'chat_mailbox_register_request', 'chat_mailbox_get_request',
                        'chat_mailbox_save_answer', 'chat_mailbox_get_answer', 'codex_models_list',
                        'codex_thread_start', 'codex_chat_store', 'codex_chat_queue', 'codex_task_get',
                    })
                else:
                    self.check_integrated_catalog(catalog)
                    self.assertEqual(catalog, codex('tools/list')['result'])
                    observed = self.call(chat, 'laf_router_models')['result']['structuredContent']
                    self.assertEqual(observed['models'], [ROUTER_MODEL])
                    self.assertTrue(observed['explicit_model_required'])
                    self.assertEqual(router_calls, [('GET', '/v1/models', None)])
                selected = next(tool for tool in catalog['tools'] if tool['name'] == 'chat_mailbox_get_request')
                self.assertEqual(selected['inputSchema']['properties']['selector']['enum'], ['registered'])

                # A non-private socket is refused before a provider call.
                endpoint.chmod(0o660)
                try:
                    refused = self.call(chat, 'codex_models_list')['result']
                    self.assertTrue(refused['isError'])
                    self.assertEqual(json.loads(refused['content'][0]['text'])['code'], 'DAEMON_ERROR_OR_UNCERTAIN')
                    self.assertEqual(peer.count('model/list'), 0)
                finally:
                    endpoint.chmod(0o600)
                models = self.data(chat, 'codex_models_list')['models']
                self.assertEqual([item['model'] for item in models], ['offline-model'])
                start = {'workspace': 'default', 'model': 'offline-model', 'reasoning_effort': 'high',
                         'request_key': 'fixture-thread'}
                self.assertEqual(self.data(chat, 'codex_thread_start', **dict(start, workspace='other'))['code'],
                                 'WORKSPACE_NOT_ALLOWED')
                thread = self.data(chat, 'codex_thread_start', **start)
                stored = {'thread_id': thread['thread_id'], 'prompt': 'Synthetic Codex request',
                          'reasoning_effort': 'high', 'request_key': 'fixture-input'}
                task = self.data(chat, 'codex_chat_store', **stored)
                self.assertEqual(task['state'], 'STORED')
                self.assertEqual(self.data(chat, 'codex_task_get', task_id=SLOT['task_id'])['code'],
                                 'TASK_NOT_OWNED')
                self.assertEqual(peer.count('turn/start'), 0)
                self.assertEqual(self.data(chat, 'codex_chat_store', **dict(stored, prompt='Different'))['code'],
                                 'REQUEST_KEY_CONFLICT')
                queued = {'task_id': task['id'], 'request_key': 'fixture-approval'}
                self.assertEqual(self.data(chat, 'codex_chat_queue', **queued)['state'], 'QUEUED')
                self.assertEqual(peer.count('turn/start'), 0)
                gateway.pump()
                self.assertEqual(peer.count('turn/start'), 1)
                turn_input = next(data for method, data in peer.calls if method == 'turn/start')
                self.assertEqual(turn_input['approvalPolicy'], 'on-request')
                self.assertEqual(turn_input['approvalsReviewer'], 'user')
                self.assertEqual(turn_input['sandboxPolicy'], {'type': 'readOnly'})
                remote = peer.threads[turn_input['threadId']]
                remote['turns'][-1].update(status='completed',
                    items=[{'type': 'agentMessage', 'id': 'reply', 'text': 'Synthetic Codex reply'}])
                remote['status'] = {'type': 'idle'}
                completed = self.data(chat, 'codex_task_get', task_id=task['id'])
                self.assertEqual((completed['state'], completed['answer']), ('COMPLETED', 'Synthetic Codex reply'))
                if router_calls is None:
                    self.assertEqual(self.data(chat, 'codex_thread_start', **dict(start, request_key='other-thread'))['code'],
                                     'THREAD_CAPACITY')
                    self.assertEqual(self.data(chat, 'codex_chat_store', **dict(stored, request_key='other-task'))['code'],
                                     'TASK_CAPACITY')

                empty = self.data(chat, 'chat_mailbox_get_request', **SELECTOR)
                self.assertEqual(empty['status'], 'NOT_FOUND')
                self.assertNotIn('request_id', empty)
                registered = dict(SLOT, request=QUESTION)
                self.assertEqual(self.data(codex, 'chat_mailbox_register_request', **registered)['status'], 'PENDING')
                pending = self.data(chat, 'chat_mailbox_get_request', **SELECTOR)
                self.assertEqual(pending['request'], QUESTION)
                answered = {key: pending[key] for key in SLOT} | {'answer': ANSWER}
                self.assertEqual(self.data(chat, 'chat_mailbox_save_answer', **answered)['status'], 'ANSWERED')
                reply = self.data(codex, 'chat_mailbox_get_answer', **SLOT)
                self.assertEqual(reply['answer'], ANSWER)
                self.assertFalse(reply['identity_verified'])
                hidden = self.data(chat, 'chat_mailbox_get_request', **SELECTOR)
                self.assertEqual(hidden['status'], 'ANSWERED')
                self.assertFalse(set(hidden) & (set(SLOT) | {'answer', 'request'}))

                if router_calls is not None:
                    submission = {'attempt_id': 'b' * 32, 'model': ROUTER_MODEL,
                                  'messages': [{'role': 'user', 'content': 'Synthetic Router request'}],
                                  'max_tokens': 8, 'timeout_seconds': 5}
                    admitted = self.call(chat, 'laf_router_submit_job', **submission)['result']['structuredContent']
                    self.assertEqual(admitted['outcome'], 'ADMITTED')
                    completed = self.call(codex, 'laf_router_get_job',
                                          handle=admitted['handle'])['result']['structuredContent']
                    self.assertEqual(completed['content'], ROUTER_REPLY)
                    self.assertEqual(completed['status'], 'completed')
                with self.frontend() as reopened:
                    self.assertEqual(self.data(reopened, 'codex_thread_start', **start)['thread_id'], thread['thread_id'])
                    self.assertEqual(self.data(reopened, 'codex_chat_store', **stored)['id'], task['id'])
                    self.assertTrue(self.data(reopened, 'codex_chat_queue', **queued)['duplicate'])
                    self.assertTrue(self.data(reopened, 'chat_mailbox_register_request', **registered)['duplicate'])
                    self.assertTrue(self.data(reopened, 'chat_mailbox_save_answer', **answered)['duplicate'])
                    self.assertEqual(self.data(reopened, 'chat_mailbox_get_answer', **SLOT)['answer'], ANSWER)
                    if router_calls is not None:
                        duplicate = self.call(reopened, 'laf_router_submit_job',
                                              **submission)['result']['structuredContent']
                        self.assertTrue(duplicate['resumed_existing_attempt'])
                        self.assertEqual(duplicate['handle'], admitted['handle'])
                        posts = [body for method, route, body in router_calls if method == 'POST']
                        self.assertEqual(posts, [{k: v for k, v in submission.items() if k != 'attempt_id'}])
                gateway.pump()
                self.assertEqual(peer.count('thread/start'), 1)
                self.assertEqual(peer.count('turn/start'), 1)

    def test_permissions_wrong_slot_and_other_writes_are_denied(self):
        self.prepare()
        self.config.chmod(0o640)
        self.assertEqual(self.command(self.launcher()).returncode, 1)
        self.assertFalse(list(self.runtime.glob('*.sqlite*')))
        self.config.chmod(0o600)
        with self.frontend() as rpc:
            for tool in ('laf_router_submit_job', 'orchestrator_submit_task', 'codex_task_submit',
                         'codex_chat_steer', 'codex_pipeline_tick'):
                self.assertEqual(self.call(rpc, tool)['error']['code'], -32602)
            outside = dict(SLOT, request_id=SLOT['task_id'], request=QUESTION)
            self.assertEqual(self.data(rpc, 'chat_mailbox_register_request', **outside)['code'],
                             'MAILBOX_SLOT_NOT_ALLOWED')
            self.assertEqual(self.call(rpc, 'chat_mailbox_get_request', **(SLOT | SELECTOR))['error']['code'], -32602)
            self.assertEqual(self.data(rpc, 'chat_mailbox_get_request', **SELECTOR)['status'], 'NOT_FOUND')
            self.marker.write_bytes(self.marker.read_bytes() + b'\n')
            self.assertEqual(self.call(rpc, 'chat_mailbox_get_request', **SELECTOR)['error']['code'], -32603)
        self.assertFalse((self.runtime / 'codex-pipeline.sqlite3').exists())

    def test_legacy_launcher_inputs_still_work(self):
        self.output(self.boot + ['prepare', '--prefix', str(self.prefix), '--sdk-python', str(self.sdk)])
        self.assertEqual(self.output(self.launcher() + ['--check'])['profile'], 'integrated-32')
        with self.frontend() as rpc:
            tools = rpc('tools/list')['result']['tools']
            self.assertEqual(len(tools), 29)
            mailbox = next(tool for tool in tools if tool['name'] == 'chat_mailbox_get_request')
            self.assertNotIn('selector', mailbox['inputSchema']['properties'])
            self.assertIn('laf_router_submit_job', {tool['name'] for tool in tools})
        legacy = json.loads(self.config.read_bytes())
        legacy.pop('runtime_source_root')
        legacy.update(schema=1, router_socket=str(self.parent / 'router.sock'), models=['legacy-model'])
        config = self.parent / 'legacy.json'
        config.write_text(json.dumps(legacy))
        config.chmod(0o600)
        self.assertEqual(self.output(self.launcher(config) + ['--check'])['profile'], 'integrated-32')
