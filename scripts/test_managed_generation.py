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
"""Owner files are disposable. Only the test peer supplies selector evidence."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr, redirect_stdout
import fcntl
import hashlib
import io
import json
import os
from pathlib import Path
import runpy
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / d) for d in ('runtime/integration', 'runtime/private_codex/src',
                                        'runtime/public_laf/mcp/src')]
import laf_managed as managed
from laf_shared_tools import DrainGate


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


class Managed(unittest.TestCase):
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


if __name__ == '__main__':
    unittest.main()
