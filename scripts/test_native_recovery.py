#!/usr/bin/env python3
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

# Added 2026-12-24: isolated native device recovery and retained-ledger tests.
# Modified 2026-12-24: verify cold and startup generation evidence without adoption.
"""Run only via the supported focused or integrated source isolation runner."""
from contextlib import closing, redirect_stderr, redirect_stdout
import copy
import hashlib
import io
import json
import os
import sqlite3
import stat
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from source_test_isolation import require_isolated
require_isolated()
import test_bootstrap_bindings as fixtures
import backend_state
import native_recovery as recovery
import resources
import scheduler
from codex_host import HostGateway, executor_snapshot
from codex_pipeline import HELD, Pipeline, PipelineError
from concurrency import lease, pool_generation
from storage import Store

boot = fixtures.boot
FIRST = '11111111-1111-4111-8111-111111111111'
SECOND = '22222222-2222-4222-8222-222222222222'
THIRD = '33333333-3333-4333-8333-333333333333'


class Recovery(unittest.TestCase):
    setUp = fixtures.BindingTests.setUp
    state = fixtures.BindingTests.state
    snapshot = fixtures.NativeSnapshotTests.snapshot
    pair = fixtures.NativeSnapshotTests.pair
    host_source = fixtures.NativeSnapshotTests.host_source

    def bind(self, *, legacy=False, imported=False):
        _, helper_sha, _ = self.pair()
        self.main = self.prefix / 'bin/codex'
        self.helper = self.prefix / 'bin/codex-code-mode-host'
        self.devices = {p.stat().st_ino: 66308 for p in (self.main, self.helper)}
        original = backend_state.file_identity

        def identity(info):
            fields = original(info)
            if info.st_ino in self.devices:
                fields[0] = self.devices[info.st_ino]
            return fields

        # Project only st_dev on the real, distinct fixture files. Hashing,
        # timestamps, modes, inode checks, leases and SQLite are real.
        for module in (backend_state, recovery):
            self.stack.enter_context(patch.object(module, 'file_identity', identity))
        self.boot = self.stack.enter_context(patch.object(recovery, 'boot_id', return_value=FIRST))
        self.fs = self.stack.enter_context(patch.object(recovery, 'filesystem_uuid', return_value='ab' * 16))
        args = ['configure-codex', '--prefix', str(self.prefix), '--native', str(self.main),
                '--sha256', self.digest, '--code-mode-host', str(self.helper),
                '--code-mode-host-sha256', helper_sha]
        if imported:
            policy = self.parent / 'policy.json'
            policy.write_text(json.dumps({'schema': 2, 'workspaces': {'default': str(self.prefix / 'workspace')},
                                          'models': ['test-model'], 'concurrency': 2, 'max_threads': 4,
                                          'max_tasks': 16, 'timeout_seconds': 120}))
            policy.chmod(0o600)
            args.extend(['--policy-file', str(policy), '--policy-sha256', backend_state.state_sha256(policy.read_bytes())])
        else:
            args.extend(['--workspace', str(self.prefix / 'workspace'), '--model', 'test-model'])
        result = self.cli(args if legacy else args + ['--pin-native-filesystem'])
        self.args = ['recover-codex-device', '--prefix', str(self.prefix),
                     '--binding-sha256', result['binding_sha256'], '--sha256', self.digest,
                     '--code-mode-host-sha256', helper_sha]
        self.original = self.executor()
        self.receipt = self.runtime / recovery.receipt_name(SECOND)

    def drift(self):
        self.boot.return_value = SECOND
        self.devices.update(dict.fromkeys(self.devices, 66306))

    def cli(self, args, expected=0):
        output, error = io.StringIO(), io.StringIO()
        with redirect_stdout(output), redirect_stderr(error):
            result = boot.main(args)
        self.assertEqual(result, expected, error.getvalue())
        if expected:
            self.assertFalse(output.getvalue())
            return error.getvalue()
        return json.loads(output.getvalue())

    def executor(self):
        return executor_snapshot(self.runtime, str(self.main))

    def pipeline(self, client=None):
        if client is None:
            client = SimpleNamespace()
        return Pipeline(self.runtime, self.state()['codex']['policy'], client,
                        instructions='fixture', policy_sha256=self.original['common_policy_sha256'])

    def stopped_files(self):
        with closing(Store(self.runtime / 'tasks.sqlite')) as store:
            scheduler.initialize(store)
        for name in ('tasks.sqlite', 'runner.lock'):
            (self.runtime / name).chmod(0o600)
        project = self.runtime.parent.parent
        with patch.object(scheduler, 'CONFIG', project / 'scheduler-config.json'), \
                patch.object(resources, 'CONFIG', project / 'resource-limits.json'):
            self.settings = scheduler.configuration(codex_pipeline=True)
        with lease(self.runtime / 'daemon.lock'), pool_generation(self.runtime, self.settings, daemon_owned=True):
            pass
        self.generation = self.runtime / 'leases/pool-generation.lock'
        self.cleanup = self.runtime / 'codex-pipeline-cleanup.json'
        self.cleanup.write_text('{"status":"RELEASED","automatic_retry":false}')
        self.cleanup.chmod(0o600)
        self.db = self.runtime / recovery.DB

    def retained(self, *, imported=False):
        self.bind(imported=imported)
        self.stopped_files()
        self.pipe = self.pipeline()
        self.pipe._mutate(lambda s: s['threads'].update({FIRST: {
            'id': FIRST, 'active_task': None, 'archived': False, 'closing': False,
            'remote_id': 'remote', 'model': 'test-model', 'history_verified': True}}))
        self.task = self.pipe.store(FIRST, 'fixture', 'request', reasoning_effort='medium')['id']
        self.pipe._mutate(lambda s: s['tasks'][self.task].update(state='COMPLETED', answer='retained'))
        self.other = self.prefix / 'receipts/fixture'
        self.other.write_bytes(b'retained receipt')
        self.drift()

    def plan(self):
        return self.cli(self.args + ['--dry-run'])['plan_sha256']

    def apply(self, plan, expected=0):
        return self.cli(self.args + ['--plan-sha256', plan], expected)

    def refuse(self):
        self.cli(self.args + ['--dry-run'], 1)
        self.assertFalse(self.receipt.exists())

    def pool_snapshot(self):
        return self.generation.read_bytes(), backend_state.file_identity(self.generation.stat())

    def refuse_generation(self, plan, code=None):
        before = self.pool_snapshot()
        paths = (self.marker, self.db, self.cleanup, self.runtime / 'tasks.sqlite')
        contents = [p.read_bytes() for p in paths]
        with patch.object(Pipeline, '__init__', side_effect=AssertionError('No pipeline restart')), \
                patch.object(Pipeline, '_dispatch', side_effect=AssertionError('No replay')):
            for args in (['--dry-run'], ['--plan-sha256', plan]):
                error = self.cli(self.args + args, 1)
                if code:
                    self.assertIn(code, error)
                self.assertFalse(self.receipt.exists())
                self.assertEqual(before, self.pool_snapshot())
                self.assertEqual(contents, [p.read_bytes() for p in paths])

    def test_default_pool_rejects_stale_mode_capacity_and_malformed_records(self):
        self.retained()
        plan = self.plan()
        raw = self.generation.read_bytes()
        good = json.loads(raw)
        ordinary = scheduler.configuration()
        self.assertNotEqual(ordinary['pool_generation'], good['generation'])
        invalid = [b'', b'{', b'\xff', b'[]', b'{}', raw.ljust(4097),
                   b'{"schema_version":1,' + raw[1:], b'[' * 1500 + b']' * 1500]
        for change in ({'generation': '0' * 64}, {'generation': ordinary['pool_generation']},
                       {'maximum_sessions': 1}, {'maximum_sessions': float(good['maximum_sessions'])},
                       {'schema_version': True}, {'extra': 1}):
            invalid.append(json.dumps({**good, **change}).encode())
        invalid.append(json.dumps({'schema_version': 2, 'generation': good['generation'],
                                   'admission_mode': 'resources'}).encode())
        for index, data in enumerate(invalid):
            with self.subTest(case=index):
                self.generation.write_bytes(data)
                self.refuse_generation(plan, 'NATIVE_RECOVERY_POOL_')

    def test_missing_or_aliased_generation_is_never_initialized(self):
        self.retained()
        plan = self.plan()
        saved = self.generation.with_suffix('.saved')
        self.generation.rename(saved)
        self.refuse()
        self.apply(plan, 1)
        self.assertFalse(self.generation.exists())
        self.assertFalse(self.receipt.exists())
        self.generation.symlink_to(saved)
        self.refuse_generation(plan)
        self.generation.unlink()
        self.generation.hardlink_to(saved)
        self.refuse_generation(plan)

    def test_default_pool_uses_both_target_prefix_files_not_importing_tree(self):
        self.retained()
        plan = self.plan()
        project = self.runtime.parent.parent
        for name, key in (('scheduler-config.json', 'task_timeout'), ('resource-limits.json', 'log_bytes')):
            with self.subTest(name=name):
                path = project / name
                raw = path.read_bytes()
                value = json.loads(raw)
                value[key] += 1
                path.write_text(json.dumps(value))
                self.refuse_generation(plan, 'NATIVE_RECOVERY_POOL_MISMATCH')
                path.write_bytes(raw)
        with patch.object(scheduler, 'CONFIG', self.parent / 'absent'), \
                patch.object(resources, 'CONFIG', self.parent / 'absent'):
            self.assertEqual(self.apply(plan)['status'], 'recovered')
            self.assertEqual(self.executor(), self.original)
        path.write_text(json.dumps(value))
        with self.assertRaisesRegex(PipelineError, 'POOL_MISMATCH'):
            self.executor()

    def test_resource_policy_cannot_use_legacy_pool_evidence(self):
        self.retained()
        plan = self.plan()
        path = self.runtime.parent.parent / 'scheduler-config.json'
        value = json.loads(path.read_bytes())
        value['resource_admission'] = {}
        path.write_text(json.dumps(value))
        self.refuse_generation(plan, 'EXTERNAL_RESOURCE_STATE_UNVERIFIED')

    def test_bound_resource_policy_refuses_without_probing_external_state(self):
        import test_resource_only as resource_fixture
        value = json.loads((self.runtime.parent.parent / 'scheduler-config.json').read_bytes())
        value.pop('maximum_sessions')
        policy = resource_fixture.policy()
        vector = resource_fixture.fixtures.v
        policy.update(capacity=vector(10000, 32 << 30, 0, 0), reserve=vector(1000, 2 << 30, 0, 0),
                      pipeline=vector(100, 512 << 20, 0, 0))
        path = self.parent / 'scheduler.json'
        path.write_text(json.dumps({**value, 'resource_admission': policy}))
        path.chmod(0o600)
        with patch('resource_admission.Ledger', side_effect=AssertionError('No external state')):
            boot.configure_resource_policy(self.prefix, policy_file=path,
                                           policy_sha256=hashlib.sha256(path.read_bytes()).hexdigest())
            self.retained()
            self.assertEqual(json.loads(self.generation.read_bytes())['schema_version'], 2)
            self.refuse_generation('0' * 64, 'EXTERNAL_RESOURCE_STATE_UNVERIFIED')

    def test_pool_plan_pins_bytes_and_inode_even_if_decoded_policy_is_identical(self):
        self.retained()
        reviewed = self.cli(self.args + ['--dry-run'])
        raw, identity = self.pool_snapshot()
        self.assertEqual(reviewed['pool_sha256'], recovery.digest({
            'identity': identity, 'sha256': hashlib.sha256(raw).hexdigest()}))
        for replace in (False, True):
            with self.subTest(replace=replace):
                if replace:
                    self.generation.rename(self.generation.with_suffix('.old'))
                self.generation.write_bytes(raw.ljust(4096))
                self.generation.chmod(0o600)
                before = self.pool_snapshot()
                self.assertIn('PLAN_CHANGED', self.apply(reviewed['plan_sha256'], 1))
                self.assertFalse(self.receipt.exists())
                current = self.cli(self.args + ['--dry-run'])
                self.assertNotEqual(current['pool_sha256'], reviewed['pool_sha256'])
                self.assertEqual(before, self.pool_snapshot())
                reviewed = current

    def test_pool_change_during_staging_refuses_before_link(self):
        self.retained()
        plan = self.plan()
        sync = os.fsync
        changed = self.generation.read_bytes() + b' '

        def mutate(fd):
            sync(fd)
            with self.assertRaises(RuntimeError):
                lease(self.generation, shared=True)
            self.generation.write_bytes(changed)

        with patch('os.fsync', mutate), patch('os.link', side_effect=AssertionError('No publication')):
            self.assertIn('STATE_CHANGED', self.apply(plan, 1))
        self.assertFalse(self.receipt.exists())
        self.assertEqual(self.generation.read_bytes(), changed)

    def test_pool_swap_after_link_leaves_unusable_receipt_without_rollback(self):
        self.retained()
        plan = self.plan()
        link = os.link
        raw = self.generation.read_bytes()

        def swap(*args, **kwargs):
            link(*args, **kwargs)
            self.generation.rename(self.generation.with_suffix('.old'))
            self.generation.write_bytes(raw)
            self.generation.chmod(0o600)

        with patch('os.link', swap):
            self.apply(plan, 1)
        published = self.receipt.read_bytes()
        with self.assertRaisesRegex(PipelineError, 'POOL_CHANGED'):
            self.executor()
        self.assertEqual(self.receipt.read_bytes(), published)
        self.assertEqual(self.generation.read_bytes(), raw)

    def test_shared_executor_and_daemon_leases_exclude_cold_recovery_and_writers(self):
        self.retained()
        before = self.pool_snapshot()
        plan = self.plan()
        with lease(self.generation, shared=True):
            self.refuse_generation(plan)
        self.apply(plan)
        with lease(self.generation), self.assertRaises(BlockingIOError):
            self.executor()
        with lease(self.runtime / 'daemon.lock'), pool_generation(self.runtime, self.settings, daemon_owned=True):
            with self.assertRaises(RuntimeError):
                lease(self.generation)
            self.assertEqual(self.executor(), self.original)
        with lease(self.generation):
            pass
        self.assertEqual(before, self.pool_snapshot())

    def test_daemon_refuses_before_adoption_and_executor_rejects_changed_generation(self):
        self.retained()
        plan = self.plan()
        with lease(self.runtime / 'daemon.lock'), \
                patch('concurrency._pin_generation', side_effect=AssertionError('No idle adoption')), \
                self.assertRaisesRegex(PipelineError, 'NATIVE_BINARY_IDENTITY_CHANGED'):
            pool_generation(self.runtime, self.settings, daemon_owned=True)
        self.apply(plan)
        receipt = self.receipt.read_bytes()
        raw = self.generation.read_bytes()
        stale = json.dumps({**json.loads(raw), 'generation': 'a' * 64}).encode()
        with lease(self.runtime / 'daemon.lock'), \
                patch('concurrency._pin_generation', side_effect=AssertionError('No idle adoption')):
            with self.assertRaisesRegex(PipelineError, 'POOL_MISMATCH'):
                pool_generation(self.runtime, {**self.settings, 'pool_generation': 'a' * 64}, daemon_owned=True)
            with lease(self.runtime / 'leases/slot-7.lock'), self.assertRaises(BlockingIOError):
                pool_generation(self.runtime, self.settings, daemon_owned=True)
            for data in (stale, b'', b'{', raw + b' '):
                with self.subTest(size=len(data)):
                    self.generation.write_bytes(data)
                    before = self.pool_snapshot()
                    with self.assertRaises(PipelineError):
                        pool_generation(self.runtime, self.settings, daemon_owned=True)
                    with self.assertRaises(PipelineError):
                        self.executor()
                    self.assertEqual(before, self.pool_snapshot())
            self.generation.unlink()
            with self.assertRaises(FileNotFoundError):
                pool_generation(self.runtime, self.settings, daemon_owned=True)
            with self.assertRaises(FileNotFoundError):
                self.executor()
            self.assertFalse(self.generation.exists())
        self.assertEqual(receipt, self.receipt.read_bytes())

    def test_old_receipt_without_pool_evidence_cannot_be_upgraded(self):
        self.retained()
        plan = self.plan()
        self.apply(plan)
        record = json.loads(self.receipt.read_bytes())
        record['plan'].pop('pool_sha256')
        record['plan']['schema'] = 1
        record['plan_sha256'] = recovery.digest(record['plan'])
        old = recovery.packed(record).encode()
        self.receipt.write_bytes(old)
        before = self.pool_snapshot()
        self.cli(self.args + ['--dry-run'], 1)
        self.apply(plan, 1)
        with self.assertRaises(PipelineError):
            self.executor()
        self.assertEqual(old, self.receipt.read_bytes())
        self.assertEqual(before, self.pool_snapshot())

    def test_executor_rechecks_pool_after_hashing_with_lease_retained(self):
        self.retained()
        self.apply(self.plan())
        with patch.object(HostGateway, 'require_host'):
            gateway = HostGateway(self.runtime, str(self.main), self.runtime.parent.parent,
                                  lambda: False, transport_factory=lambda _: self.fail('No native transport'))
        self.addCleanup(gateway.close)
        cleanup = self.cleanup.read_bytes()
        verify = recovery.verify_pair
        changed = self.generation.read_bytes() + b' '

        def mutate(*args):
            with self.assertRaises(RuntimeError):
                lease(self.generation)
            result = verify(*args)
            self.generation.write_bytes(changed)
            return result

        with patch.object(HostGateway, 'require_host'), patch.object(recovery, 'verify_pair', mutate), \
                self.assertRaisesRegex(PipelineError, 'POOL_CHANGED'):
            gateway.connect()
        self.assertIsNone(gateway.transport)
        self.assertEqual(cleanup, self.cleanup.read_bytes())
        self.assertEqual(changed, self.generation.read_bytes())

    def test_pair_recovery_preserves_hashes_rows_receipts_and_duplicate_on_restart(self):
        self.retained()
        paths = [self.marker, self.db, self.cleanup, self.other, self.runtime / 'tasks.sqlite']
        before = [path.read_bytes() for path in paths]
        with self.assertRaisesRegex(PipelineError, 'NATIVE_BINARY_IDENTITY_CHANGED'):
            self.executor()
        plan = self.plan()
        self.assertFalse(self.receipt.exists())
        result = self.apply(plan)
        self.assertEqual((result['status'], result['old_device'], result['new_device']), ('recovered', 66308, 66306))
        self.assertEqual(self.apply(plan)['status'], 'already_recovered')
        self.assertEqual(self.executor(), self.original)
        self.assertEqual([path.read_bytes() for path in paths], before)
        with patch.object(HostGateway, 'require_host'):
            gateway = HostGateway(self.runtime, str(self.main), self.runtime.parent.parent,
                                  lambda: False, transport_factory=lambda _: self.fail('No native transport'))
        self.addCleanup(gateway.close)
        self.assertEqual(gateway.snapshot, self.original)
        restarted = gateway.pipeline
        self.assertEqual(restarted.policy_hash, self.pipe.policy_hash)
        self.assertTrue(restarted.store(FIRST, 'fixture', 'request', reasoning_effort='medium')['duplicate'])
        self.assertEqual(restarted.refresh(self.task)['answer'], 'retained')
        self.assertEqual(self.executor(), self.original)

    def test_same_boot_different_filesystem_and_partial_drift_refused(self):
        self.retained()
        self.boot.return_value = FIRST
        self.refuse()
        self.boot.return_value = SECOND
        self.fs.return_value = 'cd' * 16
        self.refuse()
        self.fs.return_value = 'ab' * 16
        self.devices[self.helper.stat().st_ino] = 66308
        self.refuse()
        self.devices[self.main.stat().st_ino] = 66308
        self.refuse()
        self.assertEqual(self.executor(), self.original)

    def single_prefix(self):
        self.prefix = self.parent / 'single'
        boot.prepare_prefix(self.prefix, sdk_python=self.sdk, single_ordinary_slot=True)
        project = self.prefix / 'runtime/private_codex'
        self.runtime = project / '.runtime/main'
        self.marker = self.runtime / backend_state.FILE
        self.stack.enter_context(patch.object(scheduler, 'CONFIG', project / 'scheduler-config.json'))

    def test_legacy_single_rejects_unbound_and_stale_binding_generations(self):
        self.single_prefix()
        self.retained()
        plan = self.plan()
        settings = backend_state.single_ordinary_settings(
            self.state()['scheduler'], self.runtime.parent.parent, codex_pipeline=True)
        stale = scheduler.bind_generation(settings, self.marker.read_bytes() + b'\n')
        for candidate in (settings, stale, scheduler.configuration()):
            with self.subTest(generation=candidate['pool_generation']):
                self.assertNotEqual(candidate['pool_generation'], self.settings['pool_generation'])
                self.generation.write_text(json.dumps({'schema_version': 1, 'maximum_sessions': 1,
                                                       'generation': candidate['pool_generation']}))
                self.refuse_generation(plan, 'NATIVE_RECOVERY_POOL_MISMATCH')

    def test_legacy_single_recovery_preserves_pool_generation_and_terminal_history(self):
        from test_codex_catalog_effort import Peer

        self.single_prefix()
        self.bind()
        self.stopped_files()
        settings = scheduler.configuration(codex_pipeline=True)
        binding = self.marker.read_bytes()
        self.assertEqual(self.state()['scheduler']['profile'], 'legacy-single')
        self.assertEqual(settings['bootstrap_bindings_sha256'], backend_state.state_sha256(binding))
        self.assertEqual(settings['maximum_sessions'], 1)
        self.assertFalse(scheduler.resource_only(settings))
        generation = self.runtime / 'leases/pool-generation.lock'
        record = generation.read_bytes()
        self.assertEqual(json.loads(record), {'schema_version': 1, 'maximum_sessions': 1,
                                             'generation': settings['pool_generation']})

        # Exercise real ledger transitions against the in-memory protocol peer.
        peer = Peer(str(self.prefix / 'workspace'))
        peer.models[0].update(id='test-model', model='test-model')
        pipe = self.pipeline(peer.client)
        thread = pipe.start('default', 'test-model', 'start')['thread_id']
        request = dict(thread_id=thread, prompt='fixture', request_key='request',
                       reasoning_effort='medium', queue=True, dispatch_now=True)
        task = pipe.store(**request)['id']
        self.assertEqual(peer.count('turn/start'), 1)
        remote, = peer.threads.values()
        remote['turns'][-1].update(status='completed', items=[
            {'type': 'agentMessage', 'id': 'reply', 'text': 'retained'}])
        remote['status'] = {'type': 'idle'}
        completed = pipe.refresh(task)
        self.assertEqual((completed['state'], completed['answer']), ('COMPLETED', 'retained'))
        self.assertEqual(pipe.archive(thread, 'archive')['status'], 'ARCHIVED')
        history = pipe._mutate(copy.deepcopy)
        self.assertEqual(list(history['tasks']), [task])
        self.assertEqual([op['status'] for op in history['ops'].values()], ['SUCCEEDED'] * 4)
        calls = len(peer.calls)

        self.drift()
        with self.assertRaisesRegex(PipelineError, 'NATIVE_BINARY_IDENTITY_CHANGED'):
            self.executor()
        result = self.apply(self.plan())
        self.assertEqual(result['status'], 'recovered')
        self.assertFalse(result['execution_ready'])
        self.assertFalse(result['services_started'])
        self.assertEqual(self.marker.read_bytes(), binding)
        self.assertEqual(generation.read_bytes(), record)
        self.assertEqual(json.loads(self.receipt.read_bytes())['plan']['binding_sha256'],
                         settings['bootstrap_bindings_sha256'])
        self.assertEqual(self.executor(), self.original)
        current = scheduler.require_pool_generation(settings, codex_pipeline=True)
        self.assertEqual(current, settings)
        with lease(self.runtime / 'daemon.lock'), pool_generation(self.runtime, current, daemon_owned=True):
            self.assertEqual(generation.read_bytes(), record)
            self.assertEqual(self.executor(), self.original)
            reopened = self.pipeline(peer.client)
            self.assertEqual(reopened.policy_hash, pipe.policy_hash)
            duplicate = reopened.store(**request)
            self.assertEqual(duplicate['id'], task)
            self.assertTrue(duplicate['duplicate'])
            self.assertFalse(duplicate['automatic_retry'])
            self.assertEqual(reopened.refresh(task), completed)
            self.assertEqual(reopened._mutate(copy.deepcopy), history)
        self.assertEqual(len(peer.calls), calls)
        self.assertEqual(generation.read_bytes(), record)

        # The isolated harness cannot satisfy the daemon's real host check.
        admission = boot.admission(self.prefix)
        self.assertTrue(admission['codex']['configured'])
        self.assertEqual(admission['codex']['code'], 'NORMAL_HOST_CONTEXT_NOT_CONFIRMED')
        self.assertFalse(admission['codex']['dispatch_attempted'])
        self.assertFalse(admission['execution_ready'])

    def test_missing_or_changed_trust_inputs_and_unreviewed_apply(self):
        self.retained()
        self.cli(self.args, 1)
        self.apply('0' * 64, 1)
        for flag in ('--sha256', '--code-mode-host-sha256', '--binding-sha256'):
            args = self.args.copy()
            args[args.index(flag) + 1] = '0' * 64
            self.cli(args + ['--dry-run'], 1)
        self.cli(self.args + ['--dry-run', '--pin-native-filesystem'], 1)
        self.assertFalse(self.receipt.exists())

    def test_each_pinned_digest_is_checked_even_when_stat_matches(self):
        self.retained()
        read = os.read
        for inode in self.devices:
            def changed(fd, count):
                raw = read(fd, count)
                return raw[:-1] + b'!' if raw and os.fstat(fd).st_ino == inode else raw
            with patch('os.read', changed):
                self.assertIn('BINARY_HASH_MISMATCH', self.cli(self.args + ['--dry-run'], 1))

    def test_every_other_stat_field_for_both_files(self):
        self.retained()
        project = recovery.file_identity
        for inode in self.devices:
            for index in range(1, 7):
                def changed(info):
                    fields = project(info)
                    if info.st_ino == inode:
                        fields[index] += 1
                    return fields
                with self.subTest(inode=inode, index=index), patch.object(recovery, 'file_identity', changed):
                    self.refuse()

    def test_symlink_and_replaced_companion_refused(self):
        self.retained()
        saved = self.helper.with_suffix('.saved')
        self.helper.rename(saved)
        self.helper.symlink_to(saved)
        self.refuse()
        self.helper.unlink()
        self.helper.write_bytes(saved.read_bytes())
        self.helper.chmod(0o500)
        self.refuse()
        self.main.parent.rename(self.prefix / 'moved')
        (self.prefix / 'bin').symlink_to(self.prefix / 'moved')
        self.refuse()

    def test_old_pair_has_no_recovery_authority(self):
        self.bind(legacy=True)
        self.drift()
        self.assertIn('NATIVE_ORIGIN_REQUIRED', self.cli(self.args + ['--dry-run'], 1))
        with self.assertRaisesRegex(PipelineError, 'NATIVE_BINARY_IDENTITY_CHANGED'):
            self.executor()
        self.devices.update(dict.fromkeys(self.devices, 66308))
        self.assertEqual(self.executor(), self.original)

    def test_unknown_origin_schema_unpinned_or_null_host_refused(self):
        self.bind()
        for field, value in (('schema', True), ('schema', 2), ('boot_id', 'invalid'), ('fs_uuid', '0' * 32)):
            state = self.state()
            state['codex']['native_origin'][field] = value
            with self.assertRaises(ValueError):
                backend_state.validate_state(state, self.runtime, 1000)
        state = self.state()
        state['codex']['code_mode_host'] = None
        with self.assertRaises(ValueError):
            backend_state.validate_state(state, self.runtime, 1000)

    def test_all_held_and_pending_states_remain_intact(self):
        self.retained()
        plan = self.plan()
        for status in HELD | {'QUEUED', 'STORED', 'BLOCKED', 'UNRECOGNIZED'}:
            self.pipe._mutate(lambda s: s['tasks'][self.task].update(state=status))
            with self.subTest(status=status):
                self.refuse_generation(plan, 'MIGRATION_REQUIRES_TERMINAL_TASKS')

    def test_independent_operation_thread_cleanup_and_policy_uncertainty(self):
        self.retained()
        original = self.pipe._mutate(copy.deepcopy)
        for modify in (lambda s: s['ops']['request'].update(status='ISSUED'),
                       lambda s: s['ops']['request'].update(status='UNKNOWN'),
                       lambda s: s['threads'][FIRST].update(active_task=self.task),
                       lambda s: s['threads'][FIRST].update(history_verified=False),
                       lambda s: s.update(policy_hash='0' * 64)):
            self.pipe._mutate(lambda s: s.update(copy.deepcopy(original)))
            self.pipe._mutate(modify)
            self.refuse()
        self.pipe._mutate(lambda s: s.update(original))
        self.cleanup.write_text('{"status":"UNKNOWN"}')
        self.refuse()
        self.cleanup.unlink()
        self.refuse()

    def test_unsettled_operation_blocks_plan_and_apply_without_replay(self):
        self.retained()
        reviewed = self.plan()
        paths = (self.db, self.marker, self.cleanup, self.other, self.runtime / 'tasks.sqlite',
                 self.runtime / 'leases/pool-generation.lock')
        for status in ('ISSUED', 'UNKNOWN'):
            with self.subTest(status=status):
                # An independent uncertain dispatch alongside a terminal task.
                key = 'dispatch:' + self.task
                op = {'kind': 'dispatch', 'status': status, 'context': {'task_id': self.task},
                      'fingerprint': recovery.digest(['dispatch', self.task])}
                self.pipe._mutate(lambda s: s['ops'].update({key: op}))
                before = [p.read_bytes() for p in paths]
                # Opening a Pipeline would itself convert ISSUED to UNKNOWN.
                with patch.object(Pipeline, '__init__', side_effect=AssertionError('No pipeline restart')), \
                        patch.object(Pipeline, '_dispatch', side_effect=AssertionError('No replay')):
                    for args in (['--dry-run'], ['--plan-sha256', reviewed]):
                        error = self.cli(self.args + args, 1)
                        self.assertIn('MIGRATION_UNCERTAIN_OPERATION', error)
                        self.assertFalse(self.receipt.exists())
                        self.assertEqual([p.read_bytes() for p in paths], before)
                        with self.assertRaisesRegex(PipelineError, 'NATIVE_BINARY_IDENTITY_CHANGED'):
                            self.executor()

    def test_held_locks_and_ordinary_work(self):
        self.retained()
        for name in ('daemon.lock', 'runner.lock', 'leases/pool-generation.lock', 'leases/slot-7.lock'):
            with lease(self.runtime / name):
                self.refuse()
        with closing(sqlite3.connect(self.runtime / 'tasks.sqlite')) as db:
            db.execute("INSERT INTO tasks(id,prompt,state,created,updated) VALUES ('a','fixture','RUNNING',0,0)")
            db.commit()
        self.refuse()

    def test_reviewed_plan_and_mid_publication_drift(self):
        self.retained()
        plan = self.plan()
        self.pipe._mutate(lambda s: s['events'].append({'kind': 'changed'}))
        self.apply(plan, 1)
        plan = self.plan()
        sync = os.fsync
        def drift(fd):
            sync(fd)
            self.marker.write_bytes(self.marker.read_bytes() + b'\n')
        with patch('os.fsync', drift):
            self.apply(plan, 1)
        self.assertFalse(self.receipt.exists())

    def test_interruption_before_link_and_uncertain_directory_sync(self):
        self.retained()
        plan = self.plan()
        with patch('os.link', side_effect=OSError('interrupted')):
            self.apply(plan, 1)
        self.assertFalse(self.receipt.exists())
        with self.assertRaises(PipelineError):
            self.executor()
        sync = os.fsync
        def interrupted(fd):
            if stat.S_ISDIR(os.fstat(fd).st_mode):
                raise OSError('directory sync')
            sync(fd)
        with patch('os.fsync', interrupted):
            self.apply(plan, 1)
        self.assertEqual(self.cli(self.args + ['--dry-run'])['status'], 'already_recovered')
        self.assertEqual(self.executor(), self.original)

    def test_later_boot_and_damaged_receipt_cannot_replay(self):
        self.retained()
        self.apply(self.plan())
        self.boot.return_value = THIRD
        with self.assertRaises(PipelineError):
            self.executor()
        self.apply(self.plan())
        self.assertEqual(self.executor(), self.original)
        self.boot.return_value = SECOND
        self.receipt.write_bytes(b'{}')
        with self.assertRaises(PipelineError):
            self.executor()
        self.cli(self.args + ['--dry-run'], 1)
        self.assertEqual(self.receipt.read_bytes(), b'{}')

    def test_imported_policy_and_ledger_replacement(self):
        self.retained(imported=True)
        self.apply(self.plan())
        self.assertEqual(self.executor(), self.original)
        saved = self.db.with_suffix('.saved')
        self.db.rename(saved)
        with self.assertRaises(OSError):
            self.executor()
        self.assertFalse(self.db.exists())
        self.db.write_bytes(saved.read_bytes())
        self.db.chmod(0o600)
        with self.assertRaisesRegex(PipelineError, 'NATIVE_RECOVERY_LEDGER_CHANGED'):
            self.executor()

    def test_no_adoption_of_sqlite_journal_or_pending_transition(self):
        self.retained()
        journal = self.db.with_name(self.db.name + '-journal')
        journal.write_bytes(b'uncertain')
        self.refuse()
        self.assertEqual(journal.read_bytes(), b'uncertain')
        journal.unlink()
        with closing(sqlite3.connect(self.db)) as db:
            db.execute('CREATE TABLE pipeline_policy_transitions (state TEXT)')
            db.execute("INSERT INTO pipeline_policy_transitions VALUES ('PREPARED')")
            db.commit()
        self.refuse()

    def test_companion_replaced_while_hashing_main(self):
        self.retained()
        read = os.read
        main = self.main.stat().st_ino
        def swap(fd, count):
            raw = read(fd, count)
            if raw and os.fstat(fd).st_ino == main:
                self.helper.rename(self.helper.with_suffix('.saved'))
                self.helper.symlink_to(self.helper.with_suffix('.saved'))
            return raw
        with patch('os.read', swap):
            self.refuse()

    def test_uuid_ioctl_requires_a_complete_nonzero_uuid(self):
        for value in (bytes(17), b'\x10' + bytes(16), b'\x08' + b'x' * 16):
            with patch('fcntl.ioctl', return_value=value), self.assertRaises(PipelineError):
                recovery.filesystem_uuid(-1)
        with patch('fcntl.ioctl', return_value=b'\x10' + b'x' * 16):
            self.assertEqual(recovery.filesystem_uuid(-1), '78' * 16)
