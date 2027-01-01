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
# This header is a summary, not a separate license or an amendment to KOL-v1.
# All terms and conditions of KOL-v1 apply. See the accompanying LICENSE file for the complete license text.

# Added 2027-01-01: offline managed prefix and real entry refusal regressions.
# Modified 2027-01-02: bounded test-only stdio and shared lease witnesses.
# Modified 2027-01-02: disposable unresolved claims and restart decisions.
# Modified 2027-01-02: exercise private product v2 transactions and observation.
# Modified 2027-01-02: interrupt initial owner preparation and first selection.
# Modified 2027-01-02: v3 fixed metadata child and durable claim regressions.
# Modified 2027-01-02: observe v3 owner exit, child limits and lost wait status.
"""Disposable owner files. Only the test peer supplies v1 selector evidence."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, redirect_stderr, redirect_stdout
import errno
import fcntl
import hashlib
import io
import json
import os
from pathlib import Path
import resource
import runpy
import select
import signal
import stat
import subprocess
from subprocess import Popen as _PeerProcess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / d) for d in ('runtime/integration', 'runtime/private_codex/src',
                                        'runtime/public_laf/mcp/src')]
import laf_managed as managed
from laf_shared_tools import CompositeSharedTools, DrainGate
from laf_stdio_transport import StdioTransport
from legacy_tool_adapter import PROTOCOL, SERVER_INFO, tool_definitions


def packed(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':')).encode()


def pin(path):
    info = path.lstat()
    identity = [info.st_dev, info.st_ino, info.st_uid, info.st_mode, info.st_size,
                info.st_mtime_ns, info.st_ctime_ns]
    return hashlib.sha256(packed([identity, hashlib.sha256(path.read_bytes()).hexdigest()])).hexdigest()


def create(path, raw):
    with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), 'wb') as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())


class OwnerFixture(unittest.TestCase):
    def setUp(self):
        for name in ('subprocess.Popen', 'os.execve', 'os.execvpe', 'socket.socket.bind',
                     'socket.socket.connect', 'sqlite3.connect'):
            self.enterContext(patch(name, side_effect=AssertionError('Forbidden fixture effect')))
        self.parent = Path(self.enterContext(tempfile.TemporaryDirectory(dir=Path.home())))
        self.owner = self.parent / '.laf-managed-v1'
        self.first, self.second = (self.owner / (c * 32) for c in 'ab')
        self.lock = self.owner / 'common.lock'
        self.selector = self.owner / 'selector.json'
        self.receipt = self.owner / 'receipt.json'
        self.evidence = managed.prepare(self.first)['evidence']
        self.owner_pin = self.evidence['owner_pin']

    def peer(self, *, phase='COMMITTED', evidence=None, selector=None):
        record = self.evidence if evidence is None else evidence
        create(self.selector, packed(record) if selector is None else selector)
        create(self.receipt, packed(dict(record, phase=phase, selector_pin=pin(self.selector))))
        fd = os.open(self.owner, os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
        return pin(self.receipt)

    def check(self, proof, verified=False, prefix=None):
        result = managed.preflight(prefix or self.first, receipt_pin=proof)
        self.assertEqual(result, dict(status='blocked', execution_ready=False, selector_verified=verified,
            code='MANAGED_EXECUTION_DISABLED' if verified else 'MANAGED_EVIDENCE_UNVERIFIED'))


class Managed(OwnerFixture):
    def test_new_only_source_and_owner(self):
        self.assertFalse(self.selector.exists() or self.receipt.exists())
        self.assertFalse((self.first / 'runtime/public_laf').exists())
        self.assertEqual((self.first / 'launcher.py').read_bytes(), (ROOT / 'launcher.py').read_bytes())
        for prefix, owner in ((self.first, self.owner_pin), (self.second, None),
                              (self.second, '0' * 64), (self.parent / 'legacy', None)):
            with self.assertRaises((ValueError, OSError)):
                managed.prepare(prefix, owner_pin=owner)
        self.assertFalse(self.second.exists())
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(managed.main(['prepare', '--prefix', str(self.second),
                                           '--owner-pin', self.owner_pin]), 0)
        self.assertFalse(json.loads(output.getvalue())['execution_ready'])
        with self.assertRaises(ValueError):
            managed.boot.prepare_prefix(self.owner / ('c' * 32))
        with self.assertRaises(ValueError):
            managed.boot.configure_orchestrator(self.first)
        with self.assertRaises(ValueError):
            managed.boot.activate_config(self.first, config=self.parent / 'active')
        self.assertFalse((self.parent / 'active').exists())

    def test_committed_is_read_only_and_cli_still_refuses(self):
        proof = self.peer()
        def snapshot():
            return {path: pin(path) for path in self.owner.rglob('*') if path.is_file()}
        before = snapshot()
        self.check(proof, True)
        self.check('0' * 64)
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(managed.main(['preflight', '--prefix', str(self.first),
                                           '--receipt-pin', proof]), 1)
        self.assertTrue(json.loads(output.getvalue())['selector_verified'])
        self.assertNotIn(str(self.parent), output.getvalue())
        self.assertEqual(before, snapshot())

    def test_shared_worker_drain_and_concurrent_retired(self):
        other = managed.prepare(self.second, owner_pin=self.owner_pin)['evidence']
        self.assertEqual(other['owner_pin'], self.owner_pin)
        self.assertNotEqual(other['generation_pin'], self.evidence['generation_pin'])
        proof = self.peer()
        gate = DrainGate()
        entered, release = threading.Event(), threading.Event()
        original = managed._selection

        def paused(*args):
            result = original(*args)
            if not entered.is_set():
                entered.set()
                self.assertTrue(release.wait(15))
            return result

        def worker():
            self.assertTrue(gate.enter())
            try:
                self.check(proof, True)
            finally:
                gate.leave()

        with self.lock.open('rb') as contender, patch.object(managed, '_selection', paused), \
                ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(worker)
            try:
                self.assertTrue(entered.wait(10))
                self.assertFalse(gate.drain(0))
                self.check(proof, True)
                self.check(proof, prefix=self.second)
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(contender, fcntl.LOCK_EX | fcntl.LOCK_NB)
            finally:
                release.set()
            future.result(timeout=10)
            self.assertTrue(gate.drain(0))
            fcntl.flock(contender, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.check(proof)

    def test_uncertain_or_foreign_evidence_never_selects_either(self):
        other = managed.prepare(self.second, owner_pin=self.owner_pin)['evidence']
        for options in (None, dict(phase='PREPARED'), dict(phase='PREPARED', evidence=other),
                        dict(phase='RETIRED'), dict(phase='UNKNOWN'),
                        dict(evidence=dict(self.evidence, owner_pin='0' * 64)),
                        dict(evidence=dict(self.evidence, schema=True)),
                        dict(selector=b'{"schema":1,"schema":1}'), dict(selector=b'x' * 4097)):
            with self.subTest(options=options):
                proof = self.peer(**(options or {}))
                if options is None:
                    self.selector.unlink()
                with ThreadPoolExecutor(max_workers=2) as workers:
                    checks = [workers.submit(self.check, proof, False, p) for p in (self.first, self.second)]
                    for future in checks:
                        future.result(timeout=10)
                if options is not None:
                    self.selector.unlink()
                self.receipt.unlink()

    def test_exact_selector_receipt_and_lock_inodes(self):
        proof = self.peer()
        for path in (self.receipt, self.selector):
            tmp = self.parent / 'replacement'
            create(tmp, path.read_bytes())
            tmp.replace(path)
            self.check(proof)
            self.selector.unlink()
            self.receipt.unlink()
            proof = self.peer()
        self.lock.unlink()
        self.check(proof)
        self.assertFalse(self.lock.exists())
        create(self.lock, b'')
        self.check(proof)
        with self.assertRaises(ValueError):
            managed.prepare(self.second, owner_pin=self.owner_pin)

    def test_no_selector_repair_and_no_links(self):
        proof = self.peer()
        self.selector.unlink()
        self.check(proof)
        self.assertFalse(self.selector.exists())
        self.selector.symlink_to(self.receipt)
        self.check(proof)
        self.selector.unlink()
        self.receipt.unlink()
        proof = self.peer()
        os.link(self.receipt, self.parent / 'other')
        self.check(proof)
        (self.parent / 'other').unlink()
        self.receipt.unlink()
        self.selector.unlink()
        proof = self.peer()
        self.check(proof, True)
        self.lock.chmod(0o644)
        self.check(proof)

    def test_preparation_uses_the_locked_parent(self):
        original = managed._source
        def swap(*args):
            source = original(*args)
            self.owner.rename(self.parent / 'moved')
            self.owner.mkdir(mode=0o700)
            return source
        with patch.object(managed, '_source', swap), self.assertRaises(ValueError):
            managed.prepare(self.second, owner_pin=self.owner_pin)
        self.assertEqual(list(self.owner.iterdir()), [])

    def test_unexpected_pending_or_history_state_blocks(self):
        proof = self.peer()
        pending = self.owner / 'pending'
        create(pending, b'PREPARED')
        self.check(proof)
        pending.unlink()
        self.check(proof, True)
        ledger = self.first / managed.RUNTIME / 'codex-pipeline.sqlite3'
        create(ledger, b'unexpected state')
        self.check(proof)
        self.assertEqual(ledger.read_bytes(), b'unexpected state')

    def test_drift_while_validating_is_blocked(self):
        proof = self.peer()
        original = managed._selection
        def changed(*args):
            result = original(*args)
            replacement = self.parent / 'substitute'
            create(replacement, self.selector.read_bytes())
            replacement.replace(self.selector)
            return result
        with patch.object(managed, '_selection', changed):
            self.check(proof)

    def test_binding_and_source_replacements(self):
        for key, name in zip('bcdef', ('runtime/private_codex/src/runner.py', 'launcher.py',
                                      str(managed.RUNTIME / managed.FILE), 'plugin.json', str(managed.MANAGED_DENIAL)), strict=True):
            prefix = self.owner / (key * 32)
            evidence = managed.prepare(prefix, owner_pin=self.owner_pin)['evidence']
            proof = self.peer(evidence=evidence)
            self.check(proof, True, prefix)
            path = prefix / name
            original = path.read_bytes()
            path.write_bytes(original + b' ')
            self.check(proof, prefix=prefix)
            replacement = self.parent / 'replacement'
            create(replacement, original)
            replacement.replace(path)
            self.check(proof, prefix=prefix)
            self.selector.unlink()
            self.receipt.unlink()

    def assert_entries_blocked(self, prefix):
        import codex_host
        import daemon
        import legacy_tool_adapter
        import mcp_adapter
        import runner
        import standalone
        import laf_stdio_cli
        from laf_stdio_adapter import StdioRouterAdapter
        from laf_shared_tools import build_router_application
        from codex_pipeline import build_pipeline, Pipeline
        from chat_mailbox import Mailbox
        from mailbox_grants import GrantLedger
        from control_socket import request
        from storage import Store, rollback_database
        from notification_runtime import build_systemd_notification_runtime
        from notification_outbox import NotificationOutbox
        import isolation
        from resources import Control
        from transport import Process
        from concurrency import lease

        runtime = prefix / managed.RUNTIME
        project = runtime.parent.parent
        database = runtime / 'tasks.sqlite'
        for entry in (
            lambda: runner.Runner(runtime), lambda: daemon.Daemon(runtime),
            lambda: daemon.foreground(runtime), lambda: standalone.controller(runtime, None).__enter__(),
            lambda: codex_host.HostGateway(runtime, None, project, None),
            lambda: codex_host.DaemonPipelineProxy(runtime), lambda: request(runtime, 'status'),
            lambda: codex_host.HostTransport('unused', runtime), lambda: Control(runtime, None),
            lambda: Process([], cwd=runtime, env={}), lambda: lease(runtime / 'unused.lock'),
            lambda: legacy_tool_adapter.Adapter(runtime, runtime_project_root=project),
            lambda: mcp_adapter.Adapter(runtime, runtime_project_root=project),
            lambda: StdioRouterAdapter(runtime, router_app=None, runtime_project_root=project),
            lambda: build_router_application(socket_path=self.parent / 'unused', state_directory=prefix / 'receipts',
                                             models=['fake']),
            lambda: build_pipeline(runtime, project),
            lambda: Pipeline(runtime, {}, None, instructions='', policy_sha256=''),
            lambda: Mailbox(runtime), lambda: GrantLedger(runtime, None),
            lambda: Store(database), lambda: rollback_database(database, 'backup'),
            lambda: build_systemd_notification_runtime(runtime),
            lambda: NotificationOutbox(database, source_db_path=runtime / 'other'),
            lambda: isolation.prepare(runtime), lambda: isolation.launch(runtime, None, []),
            lambda: isolation.isolated_launch(runtime, None, []),
        ):
            with self.subTest(line=entry.__code__.co_firstlineno), self.assertRaisesRegex(ValueError, 'Managed generation'):
                entry()

        flags = ['--runtime', str(runtime)]
        anchor = ['--runtime-project-root', str(project)]
        with redirect_stderr(io.StringIO()), patch.object(laf_stdio_cli, '_components') as parts, \
                patch.object(laf_stdio_cli.importlib.metadata, 'version', return_value='1.30.0'):
            self.assertEqual(laf_stdio_cli.main(flags + anchor + ['--allow-codex-pipeline',
                '--allow-laf-router', '--laf-bootstrap-bindings']), 1)
            self.assertEqual(laf_stdio_cli.main(flags + anchor + ['--first-roundtrip']), 1)
            parts.assert_not_called()
            with patch.object(sys, 'argv', ['http', *flags, *anchor, '--transport', 'http',
                    '--local-single-user-http', '--allow-codex-pipeline', '--allow-existing-tools',
                    '--allow-laf-router', '--laf-bootstrap-bindings']), patch.object(mcp_adapter, 'Adapter') as adapter:
                self.assertEqual(mcp_adapter.main(), 1)
                adapter.assert_not_called()
            with patch.object(sys, 'argv', ['legacy', *flags]), patch.object(legacy_tool_adapter, 'Adapter') as adapter:
                self.assertEqual(legacy_tool_adapter.main(), 1)
                adapter.assert_not_called()
            for command in (['daemon'], ['status'], ['db-rollback', 'backup'], ['check']):
                with patch.object(sys, 'argv', ['runner', *flags, *command]), self.assertRaises(SystemExit) as error:
                    runner.main()
                self.assertEqual(error.exception.code, 2)
        if (runtime / 'logs').is_dir():
            self.assertEqual(list((runtime / 'logs').iterdir()), [])
        self.assertFalse(database.exists())

    def test_actual_entries_refuse_selected_retired_prepared_and_missing_markers(self):
        managed.prepare(self.second, owner_pin=self.owner_pin)
        for name in ('scheduler.configuration', 'development_poc.configure', 'runner.prepare',
                     'notification_runtime.NotificationRuntime', 'oauth_auth.OAuthJWTVerifier.from_environment',
                     'laf_mcp.router.Router', 'laf_mcp.receipts.Receipts', 'threading.Thread.start'):
            self.enterContext(patch(name, side_effect=AssertionError('Reached ' + name)))
        self.peer()
        self.assert_entries_blocked(self.first)
        self.assert_entries_blocked(self.second)
        self.selector.unlink()
        self.receipt.unlink()
        self.peer(phase='PREPARED')
        self.assert_entries_blocked(self.first)
        self.selector.unlink()
        self.receipt.unlink()
        proof = self.peer()
        marker = self.first / 'plugin.json'
        marker.write_bytes((self.second / 'plugin.json').read_bytes())
        self.assert_entries_blocked(self.first)
        self.check(proof)
        marker.unlink()
        self.check(proof)
        self.assert_entries_blocked(self.first)
        self.selector.write_bytes(b'{')
        self.assert_entries_blocked(self.first)
        self.selector.unlink()
        (self.first / managed.RUNTIME / managed.FILE).unlink()
        self.assert_entries_blocked(self.first)

    def test_moved_prefix_refuses_with_either_explicit_managed_signal(self):
        import runtime_scope
        for name in ('scheduler.configuration', 'development_poc.configure', 'runner.prepare',
                     'notification_runtime.NotificationRuntime', 'oauth_auth.OAuthJWTVerifier.from_environment',
                     'laf_mcp.router.Router', 'laf_mcp.receipts.Receipts', 'threading.Thread.start'):
            self.enterContext(patch(name, side_effect=AssertionError('Reached ' + name)))
        other = managed.prepare(self.second, owner_pin=self.owner_pin)['evidence']
        self.assertNotEqual(other['generation_pin'], self.evidence['generation_pin'])
        moved_root = self.parent / 'moved-profile'
        self.owner.rename(moved_root)
        first, second = moved_root / self.first.name, moved_root / self.second.name
        self.check('0' * 64, prefix=first)
        self.assert_entries_blocked(first)
        # The private runtime marker independently refuses if the config disappears.
        (first / 'plugin.json').unlink()
        self.assert_entries_blocked(first)
        # The explicit profile independently refuses if the runtime marker disappears.
        (second / runtime_scope.MANAGED_DENIAL).unlink()
        self.assert_entries_blocked(second)
        for prefix in (first, second):
            stale = runpy.run_path(str(prefix / 'launcher.py'))
            with self.assertRaisesRegex(ValueError, 'Managed generation'):
                stale['arguments']({}, prefix)
            # Copied runtime worker code cannot point at a different path by accident.
            project = prefix / 'runtime/private_codex'
            with patch.object(runtime_scope, 'PROJECT', project), \
                    self.assertRaisesRegex(ValueError, 'Managed generation'):
                runtime_scope.require_unmanaged(self.parent / 'unrelated')

    def test_explicit_profile_refuses_with_partial_runtime_missing(self):
        import runtime_scope
        for name in ('scheduler.configuration', 'development_poc.configure', 'runner.prepare',
                     'notification_runtime.NotificationRuntime', 'oauth_auth.OAuthJWTVerifier.from_environment',
                     'laf_mcp.router.Router', 'laf_mcp.receipts.Receipts', 'threading.Thread.start'):
            self.enterContext(patch(name, side_effect=AssertionError('Reached ' + name)))
        moved_root = self.parent / 'partial-profile'
        self.owner.rename(moved_root)
        prefix = moved_root / self.first.name
        (prefix / runtime_scope.MANAGED_DENIAL).unlink()
        daemon = prefix / 'runtime/private_codex/src/daemon.py'
        runtime = prefix / managed.RUNTIME
        launcher = runpy.run_path(str(prefix / 'launcher.py'))
        portable = runpy.run_path(str(managed.boot.PACKAGE / 'packaging/portable_launcher.py'))
        for missing in ((daemon,), (runtime,), (daemon, runtime)):
            with self.subTest(missing=missing):
                backups = [(path, path.with_name(path.name + '.missing')) for path in missing]
                for path, backup in backups:
                    path.rename(backup)
                try:
                    self.assert_entries_blocked(prefix)
                    for path, _ in backups:
                        self.assertFalse(path.exists())
                    for candidate in (launcher, portable):
                        with self.assertRaisesRegex(ValueError, 'Managed generation'):
                            candidate['check_unmanaged'](prefix)
                finally:
                    for path, backup in reversed(backups):
                        backup.rename(path)
        # A contradictory or repeated top-level field is not a permission.
        marker = prefix / 'plugin.json'
        for raw in (b'{"profile":"managed-generation","profile":"integrated-32","schema":2}',
                    b'{"schema":3,"schema":2,"profile":"integrated-32"}'):
            marker.write_bytes(raw)
            self.assert_entries_blocked(prefix)
            for candidate in (launcher, portable):
                with self.assertRaisesRegex(ValueError, 'Managed generation'):
                    candidate['check_unmanaged'](prefix)

    def test_trusted_source_sample_drift_is_blocked(self):
        proof = self.peer()
        original = managed._source
        count = 0
        def changed(*args):
            nonlocal count
            count += 1
            payload, launcher, marker = original(*args)
            return payload, launcher + (b' ' if count == 2 else b''), marker
        with patch.object(managed, '_source', changed):
            self.check(proof)
        self.assertEqual(count, 2)

    def test_copied_stale_launcher_and_worker_entries(self):
        prefix = self.first
        runtime = prefix / managed.RUNTIME
        stale = runpy.run_path(str(prefix / 'launcher.py'))
        with self.assertRaisesRegex(ValueError, 'Managed generation'):
            stale['arguments']({}, prefix)
        with redirect_stderr(io.StringIO()):
            self.assertEqual(stale['main'](['--config', str(prefix / 'plugin.json')]), 1)
        src = prefix / 'runtime/private_codex/src'
        with patch.object(sys, 'argv', ['daemon', '--serve', '--runtime', str(runtime)]), \
                self.assertRaisesRegex(ValueError, 'Managed generation'):
            runpy.run_path(str(src / 'daemon.py'), run_name='__main__')
        # Load this copy's own anchor. Even pointing at an unrelated runtime
        # cannot make its internal supervisors executable.
        import runtime_scope
        copied = runpy.run_path(str(src / 'runtime_scope.py'))
        with patch.object(runtime_scope, 'PROJECT', copied['PROJECT']), \
                patch.object(sys, 'argv', ['worker', str(self.parent)]):
            from codex_app_protocol import StdioTransport
            with patch.object(StdioTransport, '_spawn') as spawn, self.assertRaisesRegex(ValueError, 'Managed generation'):
                StdioTransport().start()
            spawn.assert_not_called()
            for script in ('ns_entry', 'isolated_entry', 'resource_entry', 'child_entry'):
                with self.subTest(script=script), self.assertRaisesRegex(ValueError, 'Managed generation'):
                    runpy.run_path(str(src / (script + '.py')), run_name='__main__')

    def test_unmanaged_exact_catalog(self):
        import runtime_scope
        # An intentionally unmanaged source package can retain public metadata
        # beside a local runtime; it is not a private managed profile marker.
        source = self.parent / 'source-layout'
        project = source / 'runtime/private_codex'
        (project / 'src').mkdir(parents=True)
        (project / 'src/daemon.py').write_text('')
        (project / '.runtime/main').mkdir(parents=True)
        (source / 'plugin.json').write_bytes((managed.boot.PACKAGE / 'plugin.json').read_bytes())
        (source / 'plugin.json').chmod(0o644)
        runtime_scope.require_unmanaged(project)
        runpy.run_path(str(managed.boot.PACKAGE / 'launcher.py'))['check_unmanaged'](source)
        from codex_host import DaemonPipelineProxy
        from laf_shared_tools import UnconfiguredRouterApplication
        from laf_stdio_adapter import StdioRouterAdapter
        prefix = self.parent / 'unmanaged'
        managed.boot.prepare_prefix(prefix)
        runtime = prefix / managed.RUNTIME
        adapter = StdioRouterAdapter(runtime, router_app=UnconfiguredRouterApplication(),
            runtime_project_root=runtime.parent.parent, pipeline=DaemonPipelineProxy(runtime),
            **{'allow_' + name.replace('-', '_'): True for name in managed.boot.CAPABILITIES})
        try:
            # e9b101e, complete ordered descriptors, including descriptions and annotations.
            self.assertEqual(len(adapter.tools), 29)
            self.assertEqual(hashlib.sha256(packed(adapter.tools)).hexdigest(),
                             '270c85ca73d9408a3e3901ed87b5ce879c6c8b1a7674b8b6badda18d4b05677b')
        finally:
            self.assertTrue(adapter.close(timeout=0))


# A fixed local client. No command, path, environment or Python source from a
# request. The alarm bounds even a stalled handshake or an unexpected open pipe.
_PEER = r"""
import hashlib, json, os, signal, sys
signal.alarm(20)
mode = sys.argv[1]
if mode == 'claim':
    lock, phase, operation = sys.argv[2:]
    os.write(2, str(os.fstat(int(lock)).st_ino).encode() + b'\n')
    if os.read(0, 1) != b'g':
        sys.exit(5)
    if phase == 'before':
        os._exit(71)
if mode == 'inherit':
    fd = int(sys.argv[2])
    os.write(1, str(os.fstat(fd).st_ino).encode() + b'\n')
    if os.read(0, 1) != b'x':
        sys.exit(2)
    os.close(fd)
    sys.exit(0)

def frame(method, tag, **params):
    request = dict(jsonrpc='2.0', method=method, params=params)
    if tag:
        request['id'] = mode + '-' + tag
    return json.dumps(request).encode() + b'\n'

def receive():
    raw = sys.stdin.buffer.readline(65537)
    if not raw.endswith(b'\n') or len(raw) > 65536:
        sys.exit(3)
    return json.loads(raw)

os.write(1, frame('initialize', 'init', protocolVersion='2025-11-25', capabilities={},
                  clientInfo=dict(name='fixture', version='1')))
hello = receive()
os.write(1, frame('notifications/initialized', None) + frame('tools/list', 'list'))
listing = receive()
tools = listing['result']['tools']
digest = hashlib.sha256(json.dumps(tools, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
listing['result'] = [len(tools), digest]
name = 'unavailable' if mode == 'denied' else 'laf_router_status'
call = frame('tools/call', 'call', name=name, arguments={})
if mode == 'claim':
    request = json.loads(call)
    request['id'] = operation
    os.write(1, json.dumps(request).encode() + b'\n')
    if phase != 'late':
        os.close(1)
        terminal = receive()
        if phase == 'after':
            os._exit(72)
        if phase == 'foreign':
            terminal['id'] = 'other'
        if phase != 'missing':
            os.write(2, json.dumps(terminal, sort_keys=True, separators=(',', ':')).encode() + b'\n')
        if phase == 'terminal':
            os._exit(73)
    sys.exit(6 if sys.stdin.buffer.read(1) else 0)
if mode == 'lost':
    os.close(0)
# A single small atomic write keeps both copies in the same admission batch.
os.write(1, call * (2 if mode == 'duplicate' else 1))
if mode != 'late':
    os.close(1)
replies = [] if mode in ('lost', 'late') else [receive()]
if mode == 'duplicate':
    replies.append(receive())
if mode != 'lost' and sys.stdin.buffer.read(1):
    sys.exit(4)
os.write(2, json.dumps([hello, listing, replies]).encode())
"""


def start_peer(parent, mode, lock=None, *, phase=None, operation=None):
    if mode not in ('success', 'denied', 'duplicate', 'lost', 'late', 'cleanup', 'inherit', 'claim'):
        raise ValueError('Unknown fixture')
    inherited = (lock,) if mode in ('inherit', 'claim') else ()
    args = [sys.executable, '-I', '-S', '-B', '-c', _PEER, mode, *map(str, inherited)]
    if mode == 'claim':
        if phase not in ('before', 'after', 'terminal', 'success', 'missing', 'foreign', 'late'):
            raise ValueError('Unknown claim phase')
        args.extend([phase, operation])
    # Only this fixed peer uses the original constructor. The ordinary Popen
    # guard stays installed throughout preparation, validation and dispatch.
    return _PeerProcess(args,
                        cwd=parent, env={}, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE, pass_fds=inherited, close_fds=True)


def reap_peer(child):
    failures = []
    try:
        if child.poll() is None:
            child.kill()
            child.wait(timeout=5)
        if child.returncode is None:
            failures.append('peer_not_reaped')
    except Exception:
        failures.append('peer_reap_error')
    # A failed reap must not skip independent pipe cleanup.
    for stream in (child.stdin, child.stdout, child.stderr):
        try:
            stream.close()
        except Exception:
            failures.append('peer_stream_close_error')
    if failures:
        raise AssertionError('Unresolved fixture peer cleanup: ' + ', '.join(failures))


def cleanup_fixture(adapter, child, transport, settle):
    # Test-only best effort: report uncertainty, attempt independent cleanup,
    # and do not even attempt the final lease release after an unresolved step.
    failures = []
    if adapter is not None:
        try:
            adapter.release.set()
        except Exception:
            failures.append('worker_release_error')
    if child is not None:
        try:
            reap_peer(child)
        except Exception:
            failures.append('peer_cleanup_unconfirmed')
    joined = transport is None
    if transport is not None:
        try:
            joined = transport.join_workers(5)
        except Exception:
            failures.append('worker_join_error')
        if not joined:
            failures.append('worker_join_unconfirmed')
    if joined and adapter is not None and not adapter.closed:
        try:
            adapter.fail_close = False
            if not adapter.close(timeout=1):
                failures.append('adapter_close_unconfirmed')
        except Exception:
            failures.append('adapter_close_error')
    if not failures:
        try:
            if not settle():
                failures.append('settlement_unconfirmed')
        except Exception:
            failures.append('settlement_error')
    if failures:
        raise AssertionError('Unresolved fixture cleanup: ' + ', '.join(failures))


class MemoryAdapter:
    """Only a synthetic status observation can reach the in-memory resource."""
    def __init__(self, mode):
        self.mode = mode
        self.stop = threading.Event()
        self.release = threading.Event()
        self.entered = threading.Event()
        self.calls = []
        self.finished = []
        self.initialized = self.ready = False
        self.audit = io.BytesIO()
        self.secondary = io.BytesIO()
        self.tools = tool_definitions(chat_mailbox=True, codex_pipeline=True, experiments=True)
        # Use the existing descriptor composition only. No backend or runtime.
        self.catalog = CompositeSharedTools(self, self, server_info=SERVER_INFO)
        self.router_names = self.catalog.router_names
        self.closed = False
        self.fail_close = mode == 'cleanup'

    def call_tool(self, *args):
        raise AssertionError('No legacy dispatch')

    def call(self, *args):
        raise AssertionError('No Router dispatch')

    @staticmethod
    def error(identifier, code, text):
        return dict(jsonrpc='2.0', id=identifier, error=dict(code=code, message=text))

    def handle(self, message):
        method = message['method']
        identifier = message.get('id')
        if method == 'initialize' and not self.initialized:
            self.initialized = True
            result = dict(protocolVersion=PROTOCOL, capabilities={'tools': {}}, serverInfo=SERVER_INFO)
        elif method == 'notifications/initialized' and self.initialized:
            self.ready = True
            return None
        elif self.ready and method == 'tools/list':
            result = dict(tools=self.catalog.tools)
        elif (self.ready and method == 'tools/call' and
              message['params'] == dict(name='laf_router_status', arguments={})):
            self.calls.append(identifier)
            self.entered.set()
            if self.mode == 'late':
                # Start the real drain only after this Router worker is active.
                self.stop.set()
                if not self.release.wait(15):
                    raise TimeoutError('Fixture release missing')
            self.audit.write(b'observed')
            self.secondary.write(b'observed')
            self.finished.append(identifier)
            result = dict(content=[dict(type='text', text='synthetic')])
        else:
            return self.error(identifier, -32602, 'Fixture denied')
        return dict(jsonrpc='2.0', id=identifier, result=result)

    def close(self, timeout):
        if not self.catalog.close(timeout=timeout):
            return False
        if self.fail_close:
            # Real partial cleanup of fixture resources: audit closed, the
            # independent in-memory stream remains open and contains work.
            raise OSError('Synthetic secondary cleanup failure')
        self.secondary.close()
        self.closed = True
        return True


class LeaseFixture(OwnerFixture):
    def exclusive(self, *, blocked):
        # A fresh open, never a dup or conversion of the shared description.
        with self.lock.open('rb') as other:
            if blocked:
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
            else:
                fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def acquire(self, proof, prefix):
        # Keep a separate, continuously held SH across the real preflight's
        # nested SH and the fixture. Check the held FD against the path again
        # after preflight and before constructing either endpoint.
        with ExitStack() as stack:
            directory = managed.boot.protected_directory(self.owner)
            stack.callback(os.close, directory)
            fd = managed.existing_lock(stack, directory, managed.LOCK, shared=True)
            def check_held():
                if prefix.parent != self.owner or managed._owner_pin(self.owner, directory, fd) != self.owner_pin:
                    raise ValueError('Fixture owner changed')

            check_held()
            result = managed.preflight(prefix, receipt_pin=proof)
            if result != dict(status='blocked', execution_ready=False, selector_verified=True,
                              code='MANAGED_EXECUTION_DISABLED'):
                raise ValueError('Unverified fixture')
            check_held()
            return stack.pop_all(), fd, check_held


class ManagedStdio(LeaseFixture):
    def witness(self, proof, mode, prefix=None):
        lease, _, check_held = self.acquire(proof, prefix or self.first)
        adapter = child = transport = None
        settled = False

        def settle():
            nonlocal settled
            # Neither status, EOF, a signal nor the close report alone suffices.
            if transport is not None and not transport.join_workers(0):
                return False
            if child is not None and child.returncode is None:
                return False
            if adapter is not None and not (adapter.closed and adapter.audit.closed and adapter.secondary.closed):
                return False
            if not settled:
                # A failed pin recheck must occur before closing the stack;
                # ExitStack callbacks could still close the FD on an error.
                check_held()
                lease.close()
                settled = True
            return True

        try:
            self.exclusive(blocked=True)
            adapter = MemoryAdapter(mode)
            child = start_peer(self.parent, mode)
            transport = StdioTransport(adapter, child.stdout.fileno(), child.stdin.fileno(),
                                       stop_event=adapter.stop, drain_timeout=.1 if mode == 'late' else 5)
            status = transport.run()
            self.assertEqual(status, int(mode in ('late', 'lost', 'duplicate', 'cleanup')))
            report = transport.report
            self.assertEqual(report['output_failed'], mode == 'lost')
            self.assertEqual(report['handles_retained'], mode in ('late', 'cleanup'))
            self.assertEqual(report['closed'], mode not in ('late', 'cleanup'))
            self.assertEqual(report['admitted'], 4)
            self.assertEqual(report['dispatch_start_failures'], 0)
            if mode == 'late':
                self.assertTrue(adapter.entered.is_set())
                self.assertFalse(transport.join_workers(0))
                self.assertEqual(report['completed'], 3)
                self.assertEqual(adapter.finished, [])
            else:
                self.assertTrue(transport.join_workers(5))
            if mode != 'lost':
                self.assertIsNone(child.poll())  # still waiting for output EOF
            self.assertFalse(settle())
            self.exclusive(blocked=True)
            child.stdin.close()
            self.assertEqual(child.wait(timeout=5), 0)
            hello, listing, replies = json.loads(child.stderr.read(4096))
            child.stdout.close()
            child.stderr.close()
            self.assertEqual(hello, dict(jsonrpc='2.0', id=mode + '-init',
                result=dict(protocolVersion=PROTOCOL, capabilities={'tools': {}}, serverInfo=SERVER_INFO)))
            self.assertEqual(listing, dict(jsonrpc='2.0', id=mode + '-list',
                result=[29, '270c85ca73d9408a3e3901ed87b5ce879c6c8b1a7674b8b6badda18d4b05677b']))
            identifier = mode + '-call'
            if mode == 'late':
                self.assertFalse(settle())
                self.exclusive(blocked=True)
                adapter.release.set()
                self.assertTrue(transport.join_workers(5))
            if mode in ('late', 'cleanup'):
                self.assertEqual(adapter.audit.closed, mode == 'cleanup')
                self.assertFalse(adapter.secondary.closed)
                self.assertEqual(adapter.secondary.getvalue(), b'observed')
                self.assertFalse(adapter.closed)
                self.assertFalse(settle())
                self.exclusive(blocked=True)
                # Explicitly resolve only the disposable in-memory resource.
                adapter.fail_close = False
                self.assertTrue(adapter.close(timeout=1))
                self.assertTrue(adapter.audit.closed and adapter.secondary.closed)
            self.assertEqual(report['completed'], 4)
            expected = [] if mode == 'denied' else [identifier]
            self.assertEqual(adapter.calls, expected)
            self.assertEqual(adapter.finished, expected)
            if mode == 'denied':
                self.assertEqual(replies, [adapter.error(identifier, -32602, 'Fixture denied')])
            elif mode in ('lost', 'late'):
                self.assertEqual(replies, [])
            else:
                expected = [dict(jsonrpc='2.0', id=identifier,
                                 result=dict(content=[dict(type='text', text='synthetic')]))]
                if mode == 'duplicate':
                    expected.append(adapter.error(None, -32600, 'Duplicate in-flight request identifier'))
                self.assertCountEqual(replies, expected)
            self.assertTrue(settle())
            self.exclusive(blocked=False)
        finally:
            cleanup_fixture(adapter, child, transport, settle)
        self.check(proof, True)

    def test_correlated_stdio_and_reaped_peer(self):
        self.witness(self.peer(), 'success')

    def test_active_worker_outlives_drain(self):
        self.witness(self.peer(), 'late')

    def test_lost_output_no_replay(self):
        self.witness(self.peer(), 'lost')

    def test_cleanup_failure_retains_lease(self):
        self.witness(self.peer(), 'cleanup')

    def test_denied_and_duplicate_admission(self):
        proof = self.peer()
        for mode in ('denied', 'duplicate'):
            with self.subTest(mode=mode):
                self.witness(proof, mode)

    def test_invalid_pins_before_endpoints(self):
        other = managed.prepare(self.second, owner_pin=self.owner_pin)['evidence']
        with patch(__name__ + '.MemoryAdapter') as adapter, patch(__name__ + '.start_peer') as spawn:
            for options in (dict(phase='PREPARED'), dict(phase='RETIRED'), dict(evidence=other),
                            dict(evidence=dict(self.evidence, owner_pin='0' * 64)),
                            dict(evidence=dict(self.evidence, generation_pin='0' * 64))):
                proof = self.peer(**options)
                with self.subTest(options=options), self.assertRaises(ValueError):
                    self.witness(proof, 'success')
                self.selector.unlink()
                self.receipt.unlink()
            proof = self.peer()
            for bad in (None, '0' * 64):
                with self.assertRaises(ValueError):
                    self.witness(bad, 'success')
            with self.assertRaises(ValueError):
                self.witness(proof, 'success', self.second)
            with self.lock.open('rb') as writer:
                fcntl.flock(writer, fcntl.LOCK_EX | fcntl.LOCK_NB)
                with self.assertRaises(BlockingIOError):
                    self.witness(proof, 'success')
            replacement = self.parent / 'new-receipt'
            create(replacement, self.receipt.read_bytes())
            replacement.replace(self.receipt)
            with self.assertRaises(ValueError):
                self.witness(proof, 'success')
            self.receipt.unlink()
            with self.assertRaises(ValueError):
                self.witness(proof, 'success')
            adapter.assert_not_called()
            spawn.assert_not_called()
        self.exclusive(blocked=False)

    def test_lock_replaced_after_validation_before_endpoints(self):
        proof = self.peer()
        original = managed.preflight

        def replace(*args, **kwargs):
            result = original(*args, **kwargs)
            self.assertTrue(result['selector_verified'])
            self.exclusive(blocked=True)
            self.lock.rename(self.parent / 'old')
            create(self.lock, b'')
            return result

        with patch.object(managed, 'preflight', replace), patch(__name__ + '.MemoryAdapter') as adapter, \
                patch(__name__ + '.start_peer') as spawn:
            with self.assertRaises(ValueError):
                self.witness(proof, 'success')
            adapter.assert_not_called()
            spawn.assert_not_called()
        self.check(proof)

    def test_exceptional_cleanup_reports_and_retains_lease(self):
        proof = self.peer()
        for failure in ('peer_cleanup_unconfirmed', 'worker_join_unconfirmed', 'worker_join_error',
                        'adapter_close_unconfirmed', 'adapter_close_error',
                        'settlement_unconfirmed', 'settlement_error'):
            with self.subTest(failure=failure):
                lease, _, check_held = self.acquire(proof, self.first)
                # These injected failures own no real child/worker resources.
                # The lease is real and must remain held until we explicitly
                # settle this disposable fixture after the negative assertion.
                adapter = Mock(closed=False)
                adapter.close.return_value = failure != 'adapter_close_unconfirmed'
                if failure == 'adapter_close_error':
                    adapter.close.side_effect = OSError('Synthetic close failure')
                child = Mock()
                transport = Mock()
                transport.join_workers.return_value = failure != 'worker_join_unconfirmed'
                if failure == 'worker_join_error':
                    transport.join_workers.side_effect = OSError('Synthetic join failure')
                settle = Mock(return_value=False)
                if failure == 'settlement_error':
                    settle.side_effect = OSError('Synthetic settlement failure')
                try:
                    with patch(__name__ + '.reap_peer', side_effect=(
                            OSError('Synthetic reap failure') if failure == 'peer_cleanup_unconfirmed'
                            else None)) as reap:
                        with self.assertRaisesRegex(AssertionError, failure):
                            cleanup_fixture(adapter, child, transport, settle)
                    adapter.release.set.assert_called_once()
                    reap.assert_called_once_with(child)
                    transport.join_workers.assert_called_once_with(5)
                    if failure.startswith('worker_join_'):
                        adapter.close.assert_not_called()
                    else:
                        adapter.close.assert_called_once_with(timeout=1)
                    if failure.startswith('settlement_'):
                        settle.assert_called_once_with()
                    else:
                        settle.assert_not_called()
                    self.exclusive(blocked=True)
                finally:
                    check_held()
                    lease.close()
                self.exclusive(blocked=False)
        # The actual reap helper must still close every known pipe after a
        # failed wait or individual close. No real peer is spawned here.
        child = Mock(returncode=None)
        child.poll.return_value = None
        child.wait.side_effect = subprocess.TimeoutExpired('fixture', 5)
        child.stdin.close.side_effect = OSError('Synthetic pipe close failure')
        with self.assertRaisesRegex(AssertionError, 'peer_reap_error, peer_stream_close_error'):
            reap_peer(child)
        child.kill.assert_called_once_with()
        child.wait.assert_called_once_with(timeout=5)
        for stream in (child.stdin, child.stdout, child.stderr):
            stream.close.assert_called_once_with()

    def test_inherited_description_alone_blocks_exclusive(self):
        lease, fd, check_held = self.acquire(self.peer(), self.first)
        child = None
        parent_closed = False
        try:
            child = start_peer(self.parent, 'inherit', fd)
            self.assertTrue(select.select([child.stdout], [], [], 5)[0])
            self.assertEqual(int(os.read(child.stdout.fileno(), 64)), self.lock.stat().st_ino)
            self.exclusive(blocked=True)
            check_held()
            lease.close()  # close only, never unlock the shared description
            parent_closed = True
            self.exclusive(blocked=True)
            child.stdin.write(b'x')
            child.stdin.close()
            self.assertEqual(child.wait(timeout=5), 0)
            self.exclusive(blocked=False)
        finally:
            if child is not None:
                reap_peer(child)
            if not parent_closed:
                check_held()
                lease.close()


# One disposable generation and operation only. Neither file belongs to the
# production inventory. Pins are retained independently by the test observer.
CLAIM = 'fixture-claim-v1.json'
SETTLEMENT = 'fixture-settlement-v1.json'
LIMIT = 1024


def append_record(directory, name, raw):
    if name not in (CLAIM, SETTLEMENT) or len(raw) > LIMIT:
        raise ValueError('Invalid fixture record')
    # Existing O_EXCL, O_NOFOLLOW, 0600 writer flushes and fsyncs the file.
    # No rollback on failure. Even partial bytes must block another attempt.
    tree = managed.boot.NewTree(directory)
    managed.boot.write_file(tree, name, raw)
    os.fsync(directory)
    current, identity = managed._file(directory, name, LIMIT)
    tree.verify()
    if current != raw:
        raise ValueError('Record changed')
    return identity


class ClaimEvidence:
    """Read-only checks for the fixture layout, never an execution grant."""
    def __init__(self, prefix, evidence, selector_pin, receipt_pin):
        self.prefix = prefix
        self.evidence = evidence
        self.selection = selector_pin, receipt_pin
        # Preparation schema 1 includes the generation and its full pin.
        # owner_pin already binds the directory identity and exact lock pin.
        self.record = dict(evidence, selector_pin=selector_pin, receipt_pin=receipt_pin,
                           operation_id='fixture-status-1', phase='UNRESOLVED')

    def operation(self, claim_pin):
        # Bind the actual request and response to this exact file incarnation.
        return self.record['operation_id'] + '-' + claim_pin

    def terminal(self, claim_pin):
        return dict(jsonrpc='2.0', id=self.operation(claim_pin),
                    result=dict(content=[dict(type='text', text='synthetic')]))

    def settlement(self, claim_pin):
        return packed(dict(schema=1, phase='SETTLED', claim_pin=claim_pin,
                           terminal=self.terminal(claim_pin)))

    def owner(self, directory, lock):
        # Narrower than production except for the two test files. In particular
        # never hide a file from preflight or temporarily rename it away.
        path = self.prefix.parent
        managed.boot.same_directory(path, directory)
        info = os.fstat(directory)
        _, lock_pin = managed._file(directory, managed.LOCK, 0)
        held = managed.file_identity(os.fstat(lock))
        current = os.stat(managed.LOCK, dir_fd=directory, follow_symlinks=False)
        owner = managed._digest([str(path), info.st_dev, info.st_ino, info.st_uid, lock_pin])
        if (held != managed.file_identity(current) or info.st_uid != os.getuid()
                or stat.S_IMODE(info.st_mode) != 0o700 or owner != self.evidence['owner_pin']):
            raise ValueError('Fixture owner or lock changed')
        required = {managed.LOCK, 'selector.json', 'receipt.json', self.prefix.name}
        names = set()
        with os.scandir(directory) as entries:
            for entry in entries:
                if entry.name not in required | {CLAIM, SETTLEMENT}:
                    raise ValueError('Unexpected fixture state')
                names.add(entry.name)
        if (not required <= names
                or managed._selection(directory, self.evidence, self.selection[1]) != self.selection):
            raise ValueError('Fixture selection changed')
        return names

    def read(self, directory, lock, claim_pin, settlement_pin=None):
        names = self.owner(directory, lock)
        if CLAIM not in names:
            if SETTLEMENT in names or settlement_pin is not None:
                raise ValueError('Orphan settlement')
            return 'absent'
        # Exact bounded bytes reject truncation, aliases, duplicate fields,
        # different operations, versions and noncanonical JSON without parsing.
        claim = managed._file(directory, CLAIM, LIMIT)
        if claim != (packed(self.record), claim_pin):
            raise ValueError('Unverified claim')
        state = 'unresolved'
        if SETTLEMENT in names or settlement_pin is not None:
            if managed._file(directory, SETTLEMENT, LIMIT) != (self.settlement(claim_pin), settlement_pin):
                raise ValueError('Unverified settlement')
            state = 'settled'
        source = managed._source(self.prefix, self.evidence['owner_pin'])
        if (managed._generation(directory, self.prefix, source) != self.evidence
                or managed._file(directory, CLAIM, LIMIT) != claim
                or (state == 'settled' and managed._file(directory, SETTLEMENT, LIMIT)
                    != (self.settlement(claim_pin), settlement_pin))
                or self.owner(directory, lock) != names):
            raise ValueError('Fixture evidence changed')
        return state

    def restart(self, claim_pin, settlement_pin=None):
        try:
            with ExitStack() as stack:
                directory = managed.boot.protected_directory(self.prefix.parent)
                stack.callback(os.close, directory)
                lock = managed.existing_lock(stack, directory, managed.LOCK, shared=False)
                state = self.read(directory, lock, claim_pin, settlement_pin)
        except BlockingIOError:
            state = 'busy'
        except (OSError, ValueError, RuntimeError, SyntaxError):
            state = 'unverified'
        return dict(state=state, new=False, replay=False)


class ManagedClaim(LeaseFixture):
    def setUp(self):
        super().setUp()
        self.proof = self.peer()
        self.expected = ClaimEvidence(self.first, self.evidence, pin(self.selector), self.proof)
        self.claim = self.owner / CLAIM
        self.history = self.owner / SETTLEMENT
        self.claim_pin = self.settlement_pin = None
        self.fresh = True

    def begin(self):
        # Only the fixture that just supplied the selector gets one attempt.
        # Restart has no creation path, even when a file has disappeared.
        if not self.fresh:
            raise ValueError('Fixture already attempted')
        self.fresh = False
        self.lease, self.fd, check = self.acquire(self.proof, self.first)
        self.enterContext(self.lease)
        self.directory = managed.boot.protected_directory(self.owner)
        self.addCleanup(os.close, self.directory)
        check()
        self.claim_pin = append_record(self.directory, CLAIM, packed(self.expected.record))
        self.check(self.proof)  # real preflight now refuses the extra file under SH
        self.assertEqual(self.expected.read(self.directory, self.fd, self.claim_pin), 'unresolved')

    def restart(self, state):
        def snapshot():
            return {p.name: managed.file_identity(p.lstat()) for p in self.owner.iterdir()}
        before = snapshot()
        with patch(__name__ + '.start_peer') as spawn, patch(__name__ + '.MemoryAdapter') as adapter:
            reader = ClaimEvidence(self.first, self.evidence, *self.expected.selection)
            decision = reader.restart(self.claim_pin, self.settlement_pin)
            self.assertEqual(decision, dict(state=state, new=False, replay=False))
            spawn.assert_not_called()
            adapter.assert_not_called()
        self.assertEqual(snapshot(), before)

    def settle(self):
        if (not self.transport.join_workers(0) or self.child.returncode != 0
                or not all(stream.closed for stream in (self.child.stdin, self.child.stdout, self.child.stderr))
                or not (self.adapter.closed and self.adapter.audit.closed and self.adapter.secondary.closed)
                or self.adapter.calls != self.adapter.finished
                or self.adapter.finished != [self.expected.operation(self.claim_pin)]
                or self.terminal != packed(self.expected.terminal(self.claim_pin)) + b'\n'):
            return False
        if self.expected.read(self.directory, self.fd, self.claim_pin) != 'unresolved':
            return False
        self.exclusive(blocked=True)
        proof = append_record(self.directory, SETTLEMENT, self.expected.settlement(self.claim_pin))
        self.assertEqual(self.expected.read(self.directory, self.fd, self.claim_pin, proof), 'settled')
        self.settlement_pin = proof
        return True

    def finish_worker(self):
        self.adapter.release.set()
        self.assertTrue(self.transport.join_workers(5))
        self.adapter.fail_close = False
        self.assertTrue(self.adapter.close(timeout=1))

    def run_peer(self, phase, *, partial=False):
        self.begin()
        self.adapter = MemoryAdapter('cleanup' if partial else phase)
        operation = self.expected.operation(self.claim_pin)
        child = self.child = start_peer(self.parent, 'claim', self.fd, phase=phase, operation=operation)
        self.addCleanup(reap_peer, child)
        self.assertTrue(select.select([child.stderr], [], [], 5)[0])
        self.assertEqual(os.read(child.stderr.fileno(), 64), str(self.lock.stat().st_ino).encode() + b'\n')
        crash = phase in ('before', 'after', 'terminal')
        if crash:
            # Only the small pipe client owns the shared description now.
            # The observing adapter stays alive to count actual effects.
            self.lease.close()
        self.exclusive(blocked=True)
        self.restart('busy')
        self.transport = StdioTransport(self.adapter, child.stdout.fileno(), child.stdin.fileno(),
                                        stop_event=self.adapter.stop, drain_timeout=.1 if phase == 'late' else 5)
        self.addCleanup(self.finish_worker)
        self.assertEqual(os.write(child.stdin.fileno(), b'g'), 1)
        self.assertEqual(self.transport.run(), int(partial or phase == 'late'))
        self.terminal = b''
        if phase not in ('before', 'after', 'missing', 'late'):
            self.assertTrue(select.select([child.stderr], [], [], 5)[0])
            self.terminal = os.read(child.stderr.fileno(), LIMIT + 1)
            if phase != 'foreign':
                self.assertEqual(self.terminal, packed(self.expected.terminal(self.claim_pin)) + b'\n')
        if not crash:
            self.assertIsNone(child.poll())
            self.assertFalse(self.settle())
        child.stdin.close()
        self.assertEqual(child.wait(timeout=5), {'before': 71, 'after': 72, 'terminal': 73}.get(phase, 0))
        self.assertEqual(child.stderr.read(1), b'')
        child.stderr.close()
        child.stdout.close()
        self.exclusive(blocked=not crash)
        self.assertEqual(self.adapter.calls, [] if phase == 'before' else [operation])
        if phase == 'late':
            self.assertFalse(self.transport.join_workers(0))
            self.assertEqual(self.adapter.finished, [])
        else:
            self.assertTrue(self.transport.join_workers(5))
            self.assertEqual(self.adapter.finished, self.adapter.calls)
        self.assertFalse(self.history.exists())

    def crash(self, phase):
        self.run_peer(phase)
        self.assertFalse(self.settle())
        self.assertFalse(self.history.exists())
        self.check(self.proof)
        self.restart('unresolved')
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(managed.main(['preflight', '--prefix', str(self.first),
                                           '--receipt-pin', self.proof]), 1)
        self.assertEqual(json.loads(output.getvalue()), dict(status='blocked', execution_ready=False,
                         selector_verified=False, code='MANAGED_EVIDENCE_UNVERIFIED'))
        self.assertEqual(pin(self.claim), self.claim_pin)
        with self.assertRaises(ValueError):
            self.acquire(self.proof, self.first)
        self.assertEqual(len(self.adapter.finished), int(phase != 'before'))

    def test_exit_before_effect(self):
        self.crash('before')

    def test_exit_after_effect(self):
        self.crash('after')

    def test_exit_after_terminal_before_settlement(self):
        self.crash('terminal')

    def test_absent_partial_malformed_and_foreign_never_repaired(self):
        self.check(self.proof, True)
        self.restart('absent')
        exact = packed(self.expected.record)
        for raw in (b'', exact[:-1], exact + b'\n', b'{' + b'"schema":1,' + exact[1:],
                    b'x' * (LIMIT + 1), packed(dict(self.expected.record, schema=True)),
                    *(packed(dict(self.expected.record, **{key: 'other'})) for key in self.expected.record)):
            with self.subTest(raw=raw[:80]):
                create(self.claim, raw)
                self.claim_pin = pin(self.claim)  # even with a matching file pin
                self.restart('unverified')
                self.check(self.proof)
                self.assertEqual(self.claim.read_bytes(), raw)
                self.claim.unlink()  # discard this damaged sample only
        self.claim.symlink_to(self.selector)
        self.restart('unverified')
        self.claim.unlink()
        create(self.history, b'{}')
        self.restart('unverified')
        self.check(self.proof)

    def test_claim_exclusive_and_read_only_after_loss(self):
        self.begin()
        with self.assertRaises(FileExistsError):
            append_record(self.directory, CLAIM, packed(self.expected.record))
        self.lease.close()
        self.restart('unresolved')
        # A byte-perfect looking terminal for another operation, even with
        # its own matching file pin, must not settle the original claim.
        create(self.history, self.expected.settlement('0' * 64))
        self.settlement_pin = pin(self.history)
        self.restart('unverified')
        self.history.unlink()  # discard only the injected foreign record
        self.settlement_pin = None
        duplicate = self.parent / 'duplicate'
        create(duplicate, self.claim.read_bytes())
        duplicate.replace(self.claim)
        self.restart('unverified')
        self.claim.unlink()
        self.restart('absent')
        self.check(self.proof, True)  # even verified selection still denies execution
        with self.assertRaisesRegex(ValueError, 'already attempted'):
            self.begin()
        self.assertFalse(self.claim.exists())

    def test_changed_generation_and_external_receipt(self):
        self.begin()
        self.lease.close()
        self.expected = ClaimEvidence(self.first, self.evidence, pin(self.selector), '0' * 64)
        self.restart('unverified')
        self.expected = ClaimEvidence(self.first, self.evidence, '0' * 64, self.proof)
        self.restart('unverified')
        self.expected = ClaimEvidence(self.first, self.evidence, pin(self.selector), self.proof)
        file = self.first / 'plugin.json'
        duplicate = self.parent / 'duplicate'
        create(duplicate, file.read_bytes())
        duplicate.replace(file)
        self.restart('unverified')

    def test_exclusive_contention_and_missing_lock(self):
        with self.lock.open('rb') as writer:
            fcntl.flock(writer, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.restart('busy')
            with self.assertRaises(BlockingIOError):
                self.acquire(self.proof, self.first)
            self.assertFalse(self.claim.exists())
        self.begin()
        self.lease.close()
        self.lock.unlink()
        self.restart('unverified')
        self.check(self.proof)

    def test_lock_replacement_blocks_settlement(self):
        self.run_peer('success')
        self.lock.rename(self.parent / 'old-lock')
        create(self.lock, b'')
        with self.assertRaises(ValueError):
            self.settle()
        self.assertFalse(self.history.exists())
        self.lease.close()
        self.restart('unverified')
        self.check(self.proof)

    def test_no_terminal_despite_clean_exit(self):
        self.run_peer('missing')
        self.assertEqual(self.terminal, b'')
        self.assertFalse(self.settle())
        self.lease.close()
        self.restart('unresolved')

    def test_foreign_terminal_despite_clean_exit(self):
        self.run_peer('foreign')
        self.assertEqual(json.loads(self.terminal)['id'], 'other')
        self.assertFalse(self.settle())
        self.lease.close()
        self.restart('unresolved')

    def test_drain_timeout_cannot_settle(self):
        self.run_peer('late')
        self.assertTrue(self.adapter.entered.is_set())
        self.assertFalse(self.settle())
        self.finish_worker()
        self.assertFalse(self.settle())
        self.lease.close()
        self.restart('unresolved')

    def test_partial_close_cannot_settle(self):
        self.run_peer('success', partial=True)
        self.assertTrue(self.adapter.audit.closed)
        self.assertFalse(self.adapter.secondary.closed)
        self.assertEqual(self.adapter.secondary.getvalue(), b'observed')
        self.assertFalse(self.settle())
        self.assertFalse(self.history.exists())
        self.exclusive(blocked=True)
        self.finish_worker()
        self.assertTrue(self.settle())
        self.lease.close()
        self.restart('settled')

    def test_sync_failure_blocks_dispatch_and_replay(self):
        sync = os.fsync

        def fail_directory(fd):
            if stat.S_ISDIR(os.fstat(fd).st_mode):
                raise OSError('Injected directory fsync failure')
            sync(fd)

        with patch('os.fsync', fail_directory), patch(__name__ + '.start_peer') as spawn:
            with self.assertRaisesRegex(OSError, 'Injected'):
                self.run_peer('success')
            spawn.assert_not_called()
        self.assertIsNone(self.claim_pin)
        self.assertTrue(self.claim.exists())
        self.lease.close()
        self.restart('unverified')
        self.check(self.proof)

    def test_failed_settlement_sync_does_not_prove_completion(self):
        self.run_peer('success')
        with patch('os.fsync', side_effect=OSError('Injected file fsync failure')):
            with self.assertRaisesRegex(OSError, 'Injected'):
                self.settle()
        self.assertIsNone(self.settlement_pin)
        self.assertTrue(self.history.exists())
        self.lease.close()
        self.restart('unverified')
        self.check(self.proof)

    def test_exact_durable_settlement_retains_history(self):
        sync = os.fsync
        synced = []

        def observe(fd):
            sync(fd)
            synced.append(os.fstat(fd).st_ino)

        with patch('os.fsync', observe):
            self.run_peer('success')
            self.assertEqual(synced, [self.claim.stat().st_ino, self.owner.stat().st_ino])
            self.assertTrue(self.settle())
        self.assertEqual(synced[2:], [self.history.stat().st_ino, self.owner.stat().st_ino])
        self.assertEqual(self.history.read_bytes(), self.expected.settlement(self.claim_pin))
        self.assertEqual(pin(self.claim), self.claim_pin)
        self.assertEqual(pin(self.history), self.settlement_pin)
        self.exclusive(blocked=True)
        self.lease.close()
        self.check(self.proof)
        self.restart('settled')
        self.restart('settled')
        self.assertEqual(len(self.adapter.finished), 1)
        self.settlement_pin = '0' * 64
        self.restart('unverified')


class ManagedOwner(unittest.TestCase):
    """Only the product writes v2 history. Every owner is disposable."""
    @classmethod
    def setUpClass(cls):
        cls.script = str(ROOT / 'runtime/integration/laf_managed.py')
        output = subprocess.run([sys.executable, '-B', cls.script, 'owner-source'],
                                check=True, capture_output=True, timeout=30)
        cls.source = json.loads(output.stdout)['source_pin']

    def command(self, args, expected='ambiguous', *, child=False):
        if child:
            process = subprocess.run([sys.executable, '-B', self.script, *args], capture_output=True,
                                     stdin=subprocess.DEVNULL, timeout=60)
            self.assertEqual(process.stderr, b'')
            code, result = process.returncode, json.loads(process.stdout)
        else:
            output = io.StringIO()
            with redirect_stdout(output):
                code = managed.main(args)
            result = json.loads(output.getvalue())
        self.assertEqual(code, int(expected == 'ambiguous'), result)
        self.assertEqual(result['status'], expected)
        self.assertIs(result['execution_ready'], False)
        if code:
            self.assertEqual(set(result), {'status', 'execution_ready'})
        return result

    def paths(self):
        self.parent = Path(self.enterContext(tempfile.TemporaryDirectory(dir=Path.home())))
        self.owner = self.parent / '.laf-managed-v1'
        self.first, self.second = (self.owner / (c * 32) for c in 'ab')
        self.lock = self.owner / 'common.lock'
        self.control = self.owner / 'control-v2'
        self.anchor = self.parent / 'external'
        self.base = ['--first', str(self.first), '--second', str(self.second),
                     '--anchor', str(self.anchor), '--source-pin', self.source]

    def prepare(self, *, child=False):
        self.paths()
        self.zero = self.command(['owner-prepare', *self.base], 'prepared', child=child)
        self.a = self.request(self.zero, 1)

    def request(self, state, number, inspect=None):
        first, second = self.zero['candidates']
        return ['owner-inspect' if inspect else 'owner-select', *self.base,
                '--first-pin', first['generation_pin'], '--second-pin', second['generation_pin'],
                '--sequence', str(number), '--operation-id', str(number) * 32,
                '--generation', (inspect or (self.first, self.second)[number - 1]).name,
                '--receipt-pin', state['receipt_pin'], '--current-pin', state['current_pin']]

    def select_a(self, *, child=False):
        self.prepare(child=child)
        self.one = self.command(self.a, 'selected', child=child)
        self.b = self.request(self.one, 2)
        self.read_a = self.request(self.one, 1, self.first)

    def snapshot(self):
        return {p: managed.file_identity(p.lstat()) for p in self.parent.rglob('*')}

    def refused(self, *commands):
        before = self.snapshot()
        for args in commands:
            self.command(args)
        self.assertEqual(before, self.snapshot())

    def assert_denied(self, target, receipt_pin):
        OwnerFixture.check(self, receipt_pin, prefix=target)
        with ExitStack() as stack:
            for name in ('subprocess.Popen', 'os.execve', 'os.execvpe', 'socket.socket.bind',
                         'socket.socket.connect', 'sqlite3.connect'):
                stack.enter_context(patch(name, side_effect=AssertionError('Unexpected runtime effect')))
            Managed.assert_entries_blocked(self, target)

    def test_product_reopen_and_retained_receipts(self):
        self.select_a(child=True)
        self.assertEqual(self.command(self.read_a, 'selected', child=True), self.one)
        two = self.command(self.b, 'selected', child=True)
        self.assertEqual(two['history'][:1], self.one['history'])
        self.assertEqual(two['candidates'], self.zero['candidates'])
        before = self.snapshot()
        for index, state in enumerate((self.zero, self.one, two)):
            self.assertEqual(state['receipt_pin'], pin(self.anchor / f'{index}.json'))
            self.assertEqual(state['sequence'], index)
            if not index:
                continue
            target = (self.first, self.second)[index - 1]
            selector = self.control / f'{index}.selector.json'
            prepared = self.control / f'{index}.prepared.json'
            committed = self.control / f'{index}.committed.json'
            intention = json.loads(prepared.read_bytes())
            self.assertEqual(intention['phase'], 'PREPARED')
            self.assertEqual(intention['prior']['receipt_pin'], pin(self.anchor / f'{index-1}.json'))
            self.assertEqual(selector.read_bytes(), packed(intention['selector']))
            self.assertEqual(intention['selector']['target'], self.zero['candidates'][index - 1])
            if index == 2:
                self.assertEqual(intention['prior'], self.one['history'][0])
            commit = json.loads(committed.read_bytes())
            self.assertEqual(commit['phase'], 'COMMITTED')
            self.assertEqual(commit['prepared_pin'], pin(prepared))
            self.assertEqual(commit['selector_pin'], pin(selector))
            self.assertEqual((self.anchor / f'{index}.json').read_bytes(),
                             packed(dict(commit, commit_pin=pin(committed))))
            status = 'retired' if index == 1 else 'selected'
            read = self.command(self.request(two, 2, target), status, child=True)
            self.assertEqual(read, dict(two, status=status))
            self.assert_denied(target, two['receipt_pin'])
        self.assertEqual(before, self.snapshot())
        self.refused(self.read_a, self.a, self.b, self.request(two, 1), self.request(two, 2))

    def test_no_legacy_adoption_or_control_downgrade(self):
        self.paths()
        managed.prepare(self.first)
        self.refused(['owner-prepare', *self.base])
        self.prepare()
        with self.assertRaises(ValueError), managed._owner(self.first):
            self.fail('v1 accepted a v2 inventory')
        with self.assertRaises(ValueError):
            managed.prepare(self.owner / ('c' * 32), owner_pin=self.zero['candidates'][0]['owner_pin'])
        self.refused(['owner-prepare', *self.base])
        self.paths()
        self.anchor.mkdir(mode=0o700)
        self.refused(['owner-prepare', *self.base])
        self.assertFalse(self.owner.exists())

    def test_explicit_inputs_only(self):
        self.select_a()
        for flag in self.b[1::2]:
            index = self.b.index(flag)
            with self.subTest(flag=flag):
                self.refused(self.b[:index] + self.b[index+2:], self.b + self.b[index:index+2])
        for flag, value in (('--source-pin', '0' * 64), ('--first-pin', '0' * 64),
                            ('--second-pin', '0' * 64), ('--receipt-pin', self.zero['receipt_pin']),
                            ('--current-pin', self.zero['current_pin']), ('--sequence', '1'),
                            ('--sequence', '03'), ('--generation', self.first.name),
                            ('--operation-id', '1' * 32), ('--operation-id', 'unknown'),
                            ('--anchor', str(self.parent / 'missing'))):
            args = self.b.copy()
            args[args.index(flag)+1] = value
            self.refused(args)
        self.refused(self.request(self.one, 1, self.second), self.a)

    def test_unknown_claim_or_foreign_inventory(self):
        for location in ('owner', 'control', 'anchor', 'generation'):
            self.select_a()
            base = self.second / 'receipts' if location == 'generation' else getattr(self, location)
            create(base / 'claim.json', b'{"phase":"UNKNOWN"}')
            self.refused(self.b, self.read_a)

    def test_replaced_lock_root_anchor_and_copied_tree(self):
        import shutil
        for name in ('lock', 'owner', 'anchor', 'second'):
            self.select_a()
            path = getattr(self, name)
            moved = self.parent / 'moved'
            path.rename(moved)
            self.refused(self.b, self.read_a)
            if path == self.lock:
                create(path, b'')
            else:
                shutil.copytree(moved, path)
            self.refused(self.b, self.read_a)

    def test_links_permissions_and_ancestry(self):
        self.paths()
        self.anchor.symlink_to(self.parent)
        self.refused(['owner-prepare', *self.base])
        self.paths()
        self.parent.chmod(0o777)
        self.refused(['owner-prepare', *self.base])
        self.select_a()
        os.link(self.anchor / '1.json', self.parent / 'link')
        self.refused(self.b, self.read_a)
        self.select_a()
        self.control.chmod(0o755)
        self.refused(self.b, self.read_a)
        self.select_a()
        (self.control / '1.selector.json').unlink()
        (self.control / '1.selector.json').symlink_to(self.anchor / '1.json')
        self.refused(self.b, self.read_a)

    def test_noncanonical_oversized_and_changed_history(self):
        for kind in ('prepared', 'selector', 'committed', 'anchor'):
            self.select_a()
            path = self.anchor / '0.json' if kind == 'anchor' else self.control / f'1.{kind}.json'
            original = path.read_bytes()
            for bad in (b'{', b'x' * 4097, b' ' + original, b'{"schema":2,' + original[1:],
                        original.replace(b'"schema":2', b'"schema":true'), original):
                path.write_bytes(bad)
                self.refused(self.b, self.read_a)

    def test_source_and_generation_identity(self):
        self.select_a()
        read = managed.boot.read_source
        def changed(path):
            return read(path) + (b'\n' if path == ROOT / 'launcher.py' else b'')
        with patch.object(managed.boot, 'read_source', changed):
            self.refused(self.b, self.read_a)
        for name in ('first', 'second'):
            if name == 'second':
                self.select_a()
            candidate = getattr(self, name)
            path = candidate / 'launcher.py'
            original = path.read_bytes()
            path.write_bytes(original + b'\n')
            self.refused(self.b, self.read_a)
            path.write_bytes(original)
            self.refused(self.b, self.read_a)

    def test_common_lock_contention_and_sync_order(self):
        self.select_a()
        with self.lock.open('rb') as fd:
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
            self.refused(self.b)
            self.command(self.read_a, 'selected')
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.refused(self.b, self.read_a)
        sync, observed = os.fsync, []
        def observe(fd):
            with self.lock.open('rb') as contender, self.assertRaises(BlockingIOError):
                fcntl.flock(contender, fcntl.LOCK_SH | fcntl.LOCK_NB)
            sync(fd)
            observed.append(os.fstat(fd).st_ino)
        with patch('os.fsync', observe):
            self.command(self.b, 'selected')
        files = [self.control / f'2.{kind}.json' for kind in ('prepared', 'selector', 'committed')]
        files.append(self.anchor / '2.json')
        self.assertEqual(observed, [p.stat().st_ino for file in files for p in (file, file.parent)])

    def test_lock_or_anchor_change_after_prepared(self):
        issue = managed._issue
        for name in ('lock', 'anchor'):
            self.select_a()
            def swap(*args):
                record = issue(*args)
                getattr(self, name).rename(self.parent / 'moved')
                return record
            with patch.object(managed, '_issue', swap):
                self.command(self.b)
            self.assertTrue((self.control / '2.prepared.json').exists())
            self.assertFalse((self.control / '2.selector.json').exists())
            self.refused(self.b, self.read_a)

    def test_partial_write_and_sync_errors(self):
        for fail_at in range(9):
            self.select_a()
            sync, count = os.fsync, 0
            def fail(fd):
                nonlocal count
                count += 1
                if count == fail_at:
                    raise OSError('sync failure')
                sync(fd)
            def partial(fd, raw):
                os.write(fd, raw[:10])
                raise OSError('short write')
            injection = patch('os.fsync', fail) if fail_at else patch.object(managed.boot, '_write_all', partial)
            with injection:
                self.command(self.b)
            self.assertEqual(count, fail_at)
            self.refused(self.b, self.read_a, self.a)

    def exit_after_sync(self, args, target, *, after):
        # Match the synced descriptor, even when a directory is synced several
        # times. Unbuffered stdout makes any premature pin visible to the parent.
        program = """
import os, runpy, sys
target, marker = sys.argv[1:3]
del sys.argv[:3]
sys.path.insert(0, os.path.dirname(sys.argv[0]))
sync = os.fsync
def interrupt(fd):
    sync(fd)
    if os.path.exists(marker) and os.path.samefile(fd, target):
        os._exit(71)
os.fsync = interrupt
runpy.run_path(sys.argv[0], run_name='__main__')
"""
        child = subprocess.run([sys.executable, '-I', '-B', '-u', '-c', program, target,
                                after, self.script, *args], stdin=subprocess.DEVNULL,
                               capture_output=True, timeout=60)
        self.assertEqual((child.returncode, child.stdout, child.stderr), (71, b'', b''))

    def refused_after_exit(self, *commands, candidates, receipt_pin=None):
        before = self.snapshot()
        for args in commands:
            self.command(args, child=True)
        for target in candidates:
            self.assert_denied(target, receipt_pin)
        self.assertEqual(before, self.snapshot())

    def test_process_loss_during_owner_prepare(self):
        for receipt in (False, True):
            with self.subTest(receipt=receipt):
                self.paths()
                prepare = ['owner-prepare', *self.base]
                initial = self.anchor / '0.json'
                if receipt:
                    self.exit_after_sync(prepare, self.anchor, after=initial)
                    self.assertEqual(json.loads(initial.read_bytes())['sequence'], 0)
                else:
                    self.exit_after_sync(prepare, self.owner, after=self.first / 'workspace')
                    self.assertFalse(initial.exists())
                self.assertEqual(self.second.exists(), receipt)
                candidates = (self.first, self.second) if receipt else (self.first,)
                for target in candidates:
                    self.assertTrue((target / 'plugin.json').is_file())
                # No generation, receipt or current pins were acknowledged.
                args = [*self.base, '--sequence', '1', '--operation-id', '1' * 32,
                        '--generation', self.first.name]
                self.refused_after_exit(prepare, ['owner-inspect', *args], ['owner-select', *args],
                                        candidates=candidates)

    def test_process_loss_during_first_owner_select(self):
        for receipt in (False, True):
            with self.subTest(receipt=receipt):
                self.prepare()
                prepared = self.control / '1.prepared.json'
                final = self.anchor / '1.json'
                record = final if receipt else prepared
                self.exit_after_sync(self.a, record.parent, after=record)
                self.assertEqual(json.loads(prepared.read_bytes())['phase'], 'PREPARED')
                self.assertEqual((self.control / '1.selector.json').exists(), receipt)
                self.assertEqual((self.control / '1.committed.json').exists(), receipt)
                if receipt:
                    self.assertEqual(json.loads(final.read_bytes())['phase'], 'COMMITTED')
                else:
                    self.assertFalse(final.exists())
                self.refused_after_exit(self.request(self.zero, 1, self.first), self.a,
                                        candidates=(self.first, self.second),
                                        receipt_pin=self.zero['receipt_pin'])

    def test_process_loss_after_each_durable_boundary(self):
        for kind in ('prepared', 'selector', 'committed', 'receipt'):
            for parent in (False, True):
                with self.subTest(kind=kind, parent=parent):
                    self.select_a()
                    record = (self.anchor / '2.json' if kind == 'receipt'
                              else self.control / f'2.{kind}.json')
                    self.exit_after_sync(self.b, record.parent if parent else record, after=record)
                    self.refused(self.b, self.read_a, self.a)
                    self.command(self.read_a, child=True)

    def v3(self, action, prior, number=1, operation='c'):
        args = self.request(prior, number)
        args[0] = 'owner-' + action + '-v3'
        args[args.index('--operation-id') + 1] = operation * 32
        return args

    def selected_v3(self):
        self.paths()
        self.control = self.owner / 'control-v3'
        self.zero = self.command(['owner-prepare-v3', *self.base], 'prepared')
        self.one = self.command(self.v3('select', self.zero, operation='1'), 'selected')
        self.qualify = self.v3('qualify', self.one)
        self.inspect = self.v3('inspect', self.one, operation='1')
        self.next_step = self.v3('select', self.one, 2, '2')
        self.claim = self.control / '1.claim.json'
        self.terminal = self.control / '1.terminal.json'

    def test_v3_exact_receipts_and_reopen(self):
        self.selected_v3()
        self.assertEqual(self.command(self.inspect, 'selected', child=True), self.one)
        wrong_target = self.qualify.copy()
        wrong_target[wrong_target.index('--generation') + 1] = self.second.name
        self.refused(self.next_step, self.v3('qualify', self.one, operation='1'),
                     self.v3('qualify', self.zero), wrong_target,
                     self.qualify + ['--terminal', 'success'], self.qualify + ['--command', 'unused'])
        qualified = self.command(self.qualify, 'qualified', child=True)
        claim = dict(schema=3, phase='CLAIMED', sequence=1, operation_id='c' * 32,
                     source_pin=self.source, target=self.zero['candidates'][0], selection_id='1' * 32,
                     selected_receipt_pin=self.one['receipt_pin'],
                     selected_sha256=hashlib.sha256((self.anchor / '1.json').read_bytes()).hexdigest())
        self.assertEqual(self.claim.read_bytes(), packed(claim))
        anchored = dict(claim, claim_pin=pin(self.claim))
        external = self.anchor / self.claim.name
        self.assertEqual(external.read_bytes(), packed(anchored))
        terminal = dict(anchored, phase='QUALIFIED', claim_receipt_pin=pin(external))
        self.assertEqual(self.terminal.read_bytes(), packed(terminal))
        settled = self.anchor / self.terminal.name
        self.assertEqual(settled.read_bytes(), packed(dict(terminal, terminal_pin=pin(self.terminal))))
        self.assertEqual(qualified['receipt_pin'], pin(settled))
        before = self.snapshot()
        self.assertEqual(self.command(self.v3('inspect', qualified), 'qualified', child=True), qualified)
        self.refused(self.inspect, self.qualify, self.next_step, self.v3('qualify', qualified, operation='d'),
                     self.v3('select', qualified, 2, 'c'))
        self.assert_denied(self.first, qualified['receipt_pin'])
        self.assertEqual(before, self.snapshot())
        second = self.command(self.v3('select', qualified, 2, '2'), 'selected')
        self.assertEqual(second['history'][0], qualified['history'][0])
        self.refused(self.v3('qualify', second, 2, 'c'))
        final = self.command(self.v3('qualify', second, 2, 'd'), 'qualified')
        self.assertEqual(self.command(self.v3('inspect', final, 2, 'd'), 'qualified', child=True), final)
        self.assertEqual(pin(settled), qualified['receipt_pin'])
        self.assert_denied(self.second, final['receipt_pin'])

    def test_v3_no_adoption_or_command_downgrade(self):
        self.paths()
        managed.prepare(self.first)
        self.refused(['owner-prepare-v3', *self.base])
        self.select_a()
        self.refused(['owner-prepare-v3', *self.base], self.v3('qualify', self.one),
                     self.v3('inspect', self.one, operation='1'), self.v3('select', self.one, 2, '2'))
        self.selected_v3()
        self.refused(['owner-prepare', *self.base], self.request(self.one, 1, self.first),
                     self.request(self.one, 2), ['owner-qualify', *self.qualify[1:]])
        with patch.object(managed.boot, 'PACKAGE', self.first), patch('subprocess.Popen') as spawn:
            self.refused(self.qualify)
            spawn.assert_not_called()
        self.assert_denied(self.first, self.one['receipt_pin'])
        with self.assertRaises(ValueError), managed._owner(self.first):
            self.fail('v1 accepted a v3 inventory')

    def test_v3_child_alone_fences_then_unresolved_claim(self):
        self.selected_v3()
        children = []
        def lost_parent(command, **kwargs):
            self.assertEqual(command, ['/proc/self/exe', '-I', '-S', '-B', '-c', managed._VERIFIER])
            self.assertEqual(kwargs['cwd'], ROOT / 'runtime/integration')
            self.assertEqual(kwargs['env'], {})
            self.assertTrue(kwargs['close_fds'])
            lock, = kwargs['pass_fds']
            self.assertTrue(os.path.samefile(lock, self.lock))
            self.assertEqual(json.loads((self.anchor / self.claim.name).read_bytes())['claim_pin'],
                             pin(self.claim))
            # Lose the parent's journal and lock while the actual verifier
            # still waits for its one input. Only the fixture owns the pipes.
            children.append(_PeerProcess(command, **kwargs))
            raise OSError('lost launch acknowledgement')
        try:
            with patch('subprocess.Popen', lost_parent):
                self.command(self.qualify)
            child, = children
            self.assertIsNone(child.poll())
            with self.lock.open('rb') as other, self.assertRaises(BlockingIOError):
                fcntl.flock(other, fcntl.LOCK_SH | fcntl.LOCK_NB)
        finally:
            for child in children:
                child.kill()
                child.communicate(timeout=5)
        self.assertLess(child.returncode, 0)
        with self.lock.open('rb') as other:
            fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.assertFalse(self.terminal.exists())
        self.refused_after_exit(self.inspect, self.qualify, self.next_step, candidates=(self.first,))

    def test_v3_exact_reply_and_authoritative_exit_required(self):
        # Real OS children: exact reply with failure, success with extra
        # output, and clean process disappearance with no receipt.
        for program, code in ((managed._VERIFIER + 'os._exit(71)', 71),
                              (managed._VERIFIER + 'os.write(1, b"x")', 0),
                              ('import sys; sys.stdin.buffer.read(4097)', 0)):
            self.selected_v3()
            children = []
            def launch(command, **kwargs):
                children.append(_PeerProcess(command, **kwargs))
                return children[-1]
            with patch.object(managed, '_VERIFIER', program), patch('subprocess.Popen', launch):
                self.command(self.qualify)
            child, = children
            self.assertEqual(child.returncode, code)
            self.assertTrue(child.stdin.closed and child.stdout.closed)
            self.assertTrue((self.anchor / self.claim.name).is_file())
            self.assertFalse(self.terminal.exists())
            self.refused(self.qualify, self.next_step)

    def test_v3_independent_child_rechecks_files(self):
        for changed in ('generation', 'receipt'):
            self.selected_v3()
            children = []
            def drift(command, **kwargs):
                path = self.first / 'launcher.py' if changed == 'generation' else self.anchor / '1.json'
                path.write_bytes(path.read_bytes() + b' ')
                children.append(_PeerProcess(command, **kwargs))
                return children[-1]
            with patch('subprocess.Popen', drift):
                self.command(self.qualify)
            child, = children
            self.assertEqual(child.returncode, 1)
            self.assertTrue(child.stdin.closed and child.stdout.closed)
            with self.assertRaises(ChildProcessError):
                os.waitpid(child.pid, os.WNOHANG)
            self.assertFalse(self.terminal.exists())
            self.refused(self.qualify, self.next_step)

    def test_v3_sync_order_close_and_revalidation(self):
        self.selected_v3()
        children, observed = [], []
        sync = os.fsync
        def observe(fd):
            with self.lock.open('rb') as other, self.assertRaises(BlockingIOError):
                fcntl.flock(other, fcntl.LOCK_SH | fcntl.LOCK_NB)
            sync(fd)
            observed.append(os.fstat(fd).st_ino)
        def launch(command, **kwargs):
            self.assertEqual(observed, [p.stat().st_ino for p in (
                self.claim, self.control, self.anchor / self.claim.name, self.anchor)])
            children.append(_PeerProcess(command, **kwargs))
            return children[-1]
        qualify = managed._qualify
        def after_reap(*args):
            qualify(*args)
            child, = children
            self.assertTrue(child.stdin.closed and child.stdout.closed)
            self.assertEqual(child.returncode, 0)
            with self.assertRaises(ChildProcessError):
                os.waitpid(child.pid, os.WNOHANG)
            self.claim.write_bytes(b'{}')
        with patch('os.fsync', observe), patch('subprocess.Popen', launch), \
                patch.object(managed, '_qualify', after_reap):
            self.command(self.qualify)
        self.assertEqual(len(observed), 4)
        self.assertEqual(self.claim.read_bytes(), b'{}')
        self.assertFalse(self.terminal.exists())
        self.refused(self.inspect, self.next_step, self.qualify)

    def test_v3_incomplete_or_malformed_history(self):
        self.selected_v3()
        qualified = self.command(self.qualify, 'qualified')
        inspect = self.v3('inspect', qualified)
        advance = self.v3('select', qualified, 2, '2')
        # In-place writes leave directory stamps intact, so these cases
        # exercise the record checks even with a current directory proof.
        self.terminal.write_bytes(self.terminal.read_bytes() + b' ')
        self.refused(inspect, advance, self.qualify)
        # Move backwards through the proof chain. Each newly damaged file
        # must be verified before the previously damaged tail can be read.
        for path, bad in ((self.anchor / self.claim.name, b'{'), (self.claim, b'{"phase":"UNKNOWN"}'),
                          (self.claim, b'x' * 4097)):
            path.write_bytes(bad)
            self.refused(inspect, advance, self.qualify)
        self.claim.unlink()
        self.refused(inspect, advance, self.qualify)
        for phase in ('claim', 'terminal'):
            self.selected_v3()
            record = self.anchor / '1.claim.json' if phase == 'claim' else self.terminal
            self.exit_after_sync(self.qualify, record.parent, after=record)
            self.assertTrue(record.exists())
            self.assertEqual(self.terminal.exists(), phase == 'terminal')
            self.assertFalse((self.anchor / self.terminal.name).exists())
            self.refused(self.inspect, self.next_step, self.qualify)

    def assert_v3_unresolved(self):
        with self.lock.open('rb') as other:
            fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
        claim = json.loads(self.claim.read_bytes())
        self.assertEqual(claim['phase'], 'CLAIMED')
        self.assertEqual((self.anchor / self.claim.name).read_bytes(),
                         packed(dict(claim, claim_pin=pin(self.claim))))
        for directory in (self.control, self.anchor):
            self.assertFalse((directory / self.terminal.name).exists())
        before = self.snapshot()
        for args in (self.inspect, self.qualify, self.next_step):
            self.command(args, child=True)
            self.assertEqual(before, self.snapshot())

    def test_v3_owner_exits_while_fixed_child_holds_lock(self):
        from source_test_isolation import require_isolated
        require_isolated()
        self.selected_v3()
        # Only the test holds the input writer. The owner opens the lock
        # after exec and dies before sending a request or running cleanup.
        program = """
import os, subprocess, sys
sys.path.insert(0, os.path.dirname(sys.argv[1]))
import laf_managed
spawn = subprocess.Popen
def interrupt(command, **kwargs):
    lock, = kwargs['pass_fds']
    if (command != ['/proc/self/exe', '-I', '-S', '-B', '-c', laf_managed._VERIFIER]
            or not kwargs['close_fds'] or not os.path.samefile(lock, sys.argv[2])):
        os._exit(70)
    kwargs['stdin'] = 0
    child = spawn(command, **kwargs)
    os.write(1, str(child.pid).encode())
    os._exit(71)
subprocess.Popen = interrupt
sys.exit(laf_managed.main(sys.argv[3:]))
"""
        reader, writer = os.pipe()
        with os.fdopen(reader, 'rb') as gate, os.fdopen(writer, 'wb') as release:
            owner = subprocess.run([sys.executable, '-I', '-B', '-c', program, self.script,
                                    self.lock, *self.qualify], stdin=gate, capture_output=True, timeout=60)
            self.assertEqual((owner.returncode, owner.stderr), (71, b''))
            pidfd = os.pidfd_open(int(owner.stdout))
            self.addCleanup(os.close, pidfd)
            exited = select.poll()
            exited.register(pidfd, select.POLLIN)
            try:
                self.assertFalse(exited.poll(0))
                with self.lock.open('rb') as other:
                    for mode in (fcntl.LOCK_SH, fcntl.LOCK_EX):
                        with self.assertRaises(BlockingIOError):
                            fcntl.flock(other, mode | fcntl.LOCK_NB)
                before = self.snapshot()
                self.command(self.next_step, child=True)
                self.assertEqual(before, self.snapshot())
                self.assertFalse(exited.poll(0))
            finally:
                release.close()
                self.assertTrue(dict(exited.poll(5000)).get(pidfd, 0) & select.POLLIN)
        self.assert_v3_unresolved()

    def limited_verifier(self, suffix, expected, *, launch_delay=0):
        from source_test_isolation import require_isolated
        require_isolated()
        self.selected_v3()
        children = []

        def cpu_seconds():
            usage = resource.getrusage(resource.RUSAGE_CHILDREN)
            return usage.ru_utime + usage.ru_stime

        def launch(command, **kwargs):
            started = time.monotonic()
            if launch_delay:
                time.sleep(launch_delay)
            kwargs['stderr'] = subprocess.PIPE
            child = _PeerProcess(command, **kwargs)
            self.enterContext(child.stderr)
            child.kill = Mock(wraps=child.kill)
            child.wait = Mock(wraps=child.wait)
            children.append((child, started))
            return child

        # Run the real verifier through its reply before the test-only tail.
        with patch.object(managed, '_VERIFIER', managed._VERIFIER + suffix), \
                patch('subprocess.Popen', launch):
            cpu_before = cpu_seconds()
            self.command(self.qualify)
            (child, started), = children
            elapsed = time.monotonic() - started
            cpu = cpu_seconds() - cpu_before
        self.assertEqual(child.returncode, expected)
        self.assertEqual(child.stderr.read(256), b'ready')
        self.assertTrue(child.stdin.closed and child.stdout.closed)
        with self.assertRaises(ChildProcessError):
            os.waitpid(child.pid, os.WNOHANG)
        self.assert_v3_unresolved()
        return child, elapsed, cpu

    def test_v3_wall_deadline_attempts_termination(self):
        # Separate the owner's earlier deadline from the child's still
        # armed alarm. Neither the clock nor the termination is simulated.
        child, elapsed, _ = self.limited_verifier("""
if not 0 < signal.getitimer(signal.ITIMER_REAL)[0] <= 20:
    os._exit(70)
os.write(2, b'ready')
signal.pause()
""", -signal.SIGKILL, launch_delay=2)
        child.kill.assert_called_once_with()
        child.wait.assert_called_once_with(timeout=5)
        # Launch follows the deadline calculation. Allow for scheduling
        # around the check and for the bounded wait after the kill attempt.
        self.assertTrue(19.9 <= elapsed < 26, elapsed)

    def test_v3_cpu_limit_kills_verifier(self):
        child, _, cpu = self.limited_verifier("""
import time
if resource.getrlimit(resource.RLIMIT_CPU) != (10, 10):
    os._exit(70)
os.write(2, b'ready')
while time.process_time() < 11:
    pass
os._exit(70)
""", -signal.SIGKILL)
        child.kill.assert_not_called()
        self.assertGreaterEqual(cpu, 9.5)

    def test_v3_address_space_limit_refuses_mapping(self):
        child, _, _ = self.limited_verifier("""
import errno, mmap
size = 256 << 20
if resource.getrlimit(resource.RLIMIT_AS) != (size, size):
    os._exit(70)
os.write(2, b'ready')
try:
    mmap.mmap(-1, size, flags=mmap.MAP_PRIVATE | mmap.MAP_ANONYMOUS, prot=mmap.PROT_READ)
except OSError as error:
    if error.errno == errno.ENOMEM:
        os._exit(72)
os._exit(70)
""", 72)
        child.kill.assert_not_called()

    def test_v3_waitpid_status_already_consumed(self):
        from source_test_isolation import require_isolated
        require_isolated()
        self.selected_v3()
        children, consumed, errors = [], [], []
        waitpid = os.waitpid

        def launch(command, **kwargs):
            children.append(_PeerProcess(command, **kwargs))
            return children[-1]

        def competing_wait(pid, flags):
            child, = children
            self.assertEqual((pid, flags), (child.pid, os.WNOHANG))
            result = waitpid(pid, flags)
            if not result[0]:
                return result
            # The other waiter owns the real exit. Leave the exact reply
            # unread and let the owner's syscall report genuine ECHILD.
            child.returncode = os.waitstatus_to_exitcode(result[1])
            consumed.append(child.returncode)
            try:
                return waitpid(pid, flags)
            except ChildProcessError as error:
                errors.append(error.errno)
                raise

        with patch('subprocess.Popen', launch), patch('os.waitpid', competing_wait):
            self.command(self.qualify)
        self.assertEqual((consumed, errors), ([0], [errno.ECHILD]))
        child, = children
        self.assertTrue(child.stdin.closed and child.stdout.closed)
        self.assert_v3_unresolved()


if __name__ == '__main__':
    unittest.main()
