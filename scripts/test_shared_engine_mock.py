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

# Added 2026-12-25 for isolated shared-engine contract tests.

"""Synthetic clock and synthetic work only. No CACT, model or transport."""

from dataclasses import replace
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from scripts.source_test_isolation import require_isolated
require_isolated()

from inference.laf_service.core import GIB, ServiceError
from inference.laf_service.core_server import load_config
from inference.laf_service.shared_engine_mock import Resident, SharedMockClient, SyntheticEngine, Terminal


def resident():
    profile = {'id': 'synthetic', 'reference': 'synthetic:one', 'digest': 'sha256:' + 'a' * 64,
               'options': {'num_ctx': 8192, 'num_gpu': 12, 'num_thread': 2, 'num_batch': 32,
                           'temperature': 0, 'seed': 42}}
    return Resident('engine-one', 'runner-1', 'owner-expiry-1', profile, 4 * GIB)


def engine(**changes):
    sample = dict(mem_available=8 * GIB, vram_total=10 * GIB, vram_used=8 * GIB,
                  swap_used=0, pswpin=0, pswpout=0, psi_full_avg10=0)
    return SyntheticEngine(resident(), sample, atomic_existing_only=True, **changes)


def client(fake):
    return SharedMockClient(fake, resident(), shared=True)


def request(**changes):
    return dict({'model': 'synthetic', 'messages': [{'role': 'user', 'content': 'synthetic'}],
                 'timeout_seconds': 1, 'max_tokens': 1}, **changes)


class SharedTests(unittest.TestCase):
    def test_public_copy_matches(self):
        root = Path(__file__).resolve().parents[1]
        source = 'inference/laf_service/shared_engine_mock.py'
        self.assertEqual((root / source).read_bytes(), (root / 'runtime/public_laf' / source).read_bytes())

    def test_production_core_does_not_accept_shared_configuration(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'fixture.json'
            config = dict(ollama_profiles=[resident().profile], flash_enabled=False,
                          default_model='synthetic', state_dir='/state', runtime_dir='/runtime',
                          lifecycle_runtime_dir='/lifecycle')
            path.write_text(json.dumps(config))
            path.chmod(0o600)
            self.assertEqual(load_config(path), config)
            for key in ('shared', 'shared_engine', 'atomic_existing_only'):
                path.write_text(json.dumps(dict(config, **{key: True})))
                with self.subTest(key=key), self.assertRaises(ServiceError):
                    load_config(path)

    def test_opt_in_requires_exact_synthetic_capability(self):
        fake = engine()
        with self.assertRaises(ServiceError):
            SharedMockClient(fake, resident())
        for unsupported in (None, object(), Mock(spec=SyntheticEngine)):
            with self.assertRaises(ServiceError):
                client(unsupported)
        for key, invalid in [('atomic_existing_only', 1), ('atomic_existing_only', False),
                             ('selector_fallback', True), ('server_owned_policy', None)]:
            with self.subTest(key=key), patch.object(fake, key, invalid), self.assertRaises(ServiceError):
                client(fake)
        self.assertEqual(fake.dispatches, 0)

    def test_preflight_refuses_unverified_identity_or_profile(self):
        fake = engine()
        lane = client(fake)
        for rows in ([], None, [resident(), resident()], [None],
                     [replace(resident(), engine='other')], [replace(resident(), policy='changed')],
                     [replace(resident(), runner_generation='runner-2')]):
            fake.rows = rows
            with self.assertRaises(ServiceError):
                lane.submit(request())
        for field, wrong in [('reference', 'other:one'), ('digest', 'sha256:' + 'b' * 64),
                             ('id', 'other'), ('digest', None)]:
            fake.rows = [resident()]
            fake.rows[0].profile[field] = wrong
            with self.subTest(field=field), self.assertRaises(ServiceError):
                lane.submit(request())
        for value in (0, -1, True, 1.0, None, '1', 9 * GIB):
            fake.rows = [replace(resident(), size_vram=value)]
            with self.subTest(value=value), self.assertRaises(ServiceError):
                lane.submit(request())
        self.assertEqual(fake.dispatches, 0)

    def test_atomic_refusal_after_good_preflight(self):
        for drift in ('lost', 'options', 'replacement', 'selector', 'capability', 'pressure', 'expired'):
            fake = engine()
            lane = client(fake)
            begin = fake.begin

            def race(*args):
                if drift == 'lost':
                    fake.rows.clear()
                elif drift == 'options':
                    fake.rows[0].profile['options']['num_thread'] += 1
                elif drift == 'replacement':
                    fake.rows = [replace(resident(), runner_generation='runner-2')]
                elif drift == 'selector':
                    fake.selector_fallback = True
                elif drift == 'capability':
                    fake.atomic_existing_only = False
                elif drift == 'pressure':
                    fake.resources['psi_full_avg10'] = 11
                else:
                    fake.advance(1000)
                return begin(*args)

            with self.subTest(drift=drift), patch.object(fake, 'begin', race), self.assertRaises(ServiceError):
                lane.submit(request())
            self.assertEqual(fake.dispatches, 0)
            self.assertIsNone(fake.slot)

    def test_core_request_limits_and_no_overrides(self):
        fake = engine()
        lane = client(fake)
        for change in (dict(model='other'), dict(timeout_seconds=301), dict(max_tokens=True),
                       dict(messages=[{'role': 'user', 'content': 'x' * 8000}]),
                       dict(options={}), dict(runner='other'), dict(keep_alive=0), dict(url='other')):
            with self.subTest(field=next(iter(change))), self.assertRaises(ValueError):
                lane.submit(request(**change))
        self.assertEqual(fake.dispatches, 0)

    def test_receipt_ownership_single_slot_and_retention(self):
        fake = engine()
        owner, other = client(fake), client(fake)
        first = owner.submit(request())
        for lane in (owner, other):
            with self.assertRaises(ServiceError):
                lane.submit(request())
        with self.assertRaises(KeyError):
            other.cancel(first)
        other.close()
        self.assertEqual(owner.receipt(first)['status'], 'running')
        fake.advance(100)
        reply = owner.receipt(first)
        self.assertEqual((reply['status'], reply['id'], reply['model']), ('completed', first, 'synthetic'))
        reply['result'].clear()
        self.assertEqual(owner.receipt(first)['result']['content'], 'synthetic')
        for _ in range(127):
            key = owner.submit(request())
            fake.advance(100)
            self.assertEqual(owner.receipt(key)['status'], 'completed')
        with self.assertRaises(ServiceError):
            owner.submit(request())
        fake.advance(601000)
        owner.submit(request())
        with self.assertRaises(KeyError):
            owner.receipt(first)

    def test_resource_reserves_pressure_swap_and_admission_latch(self):
        for key, bad in [('vram_used', 8 * GIB + 1), ('mem_available', 8 * GIB - 1),
                         ('psi_full_avg10', 10.1), ('psi_full_avg10', float('nan')),
                         ('swap_used', GIB // 2 + 1), ('pswpin', GIB), ('pswpout', GIB),
                         ('vram_total', None), ('admitted', False)]:
            fake = engine()
            lane = client(fake)
            baseline = fake.resources.copy()
            if key == 'admitted':
                fake.admitted = bad
            else:
                fake.resources[key] = bad
            with self.subTest(key=key), self.assertRaises(ServiceError):
                lane.submit(request())
            fake.resources = baseline
            fake.admitted = True
            with self.assertRaises(ServiceError):
                lane.submit(request())
            self.assertEqual(fake.dispatches, 0)

    def test_running_pressure_failure_cancels_only_owned_request(self):
        fake = engine(request_cancel=True)
        fake.peer_until_ms = 450
        lane = client(fake)
        key = lane.submit(request())
        fake.resources['mem_available'] -= 1
        self.assertEqual(lane.receipt(key)['status'], 'failed')
        self.assertEqual((fake.cancelled_id, fake.peer_until_ms), (key, 450))
        self.assertTrue(fake.fault)

    def test_slot_loss_or_replacement_fences_all_clients(self):
        for corrupt in (None, 'foreign'):
            fake = engine(request_cancel=True)
            owner, other = client(fake), client(fake)
            key = owner.submit(request())
            fake.slot = corrupt
            # A separate claim must gate every client even before the owner reads.
            with self.subTest(corrupt=corrupt):
                for lane in (owner, other):
                    with self.assertRaises(ServiceError):
                        lane.submit(request())
                with patch.object(fake, 'cancel') as cancel:
                    owner.cancel(key)
                    cancel.assert_not_called()
                self.assertEqual(owner.receipt(key)['status'], 'uncertain')
                self.assertIsNone(owner.receipt(key)['result'])
                self.assertEqual(fake.slot, corrupt)
                fake.slot = None
                for lane in (owner, other, client(fake)):
                    with self.assertRaises(ServiceError):
                        lane.submit(request())
                self.assertEqual(fake.dispatches, 1)

    def test_lost_ack_after_slot_disappears_fences_all_clients(self):
        fake = engine()
        owner, other = client(fake), client(fake)
        begin = fake.begin

        def lost_ack(*args):
            begin(*args)
            fake.slot = None
            raise TimeoutError()

        with patch.object(fake, 'begin', lost_ack):
            key = owner.submit(request())
        self.assertEqual(owner.receipt(key)['status'], 'uncertain')
        self.assertIsNone(owner.receipt(key)['result'])
        for lane in (owner, other, client(fake)):
            with self.assertRaises(ServiceError):
                lane.submit(request())
        self.assertEqual(fake.dispatches, 1)

    def test_terminal_slot_loss_after_observation_fences_all_clients(self):
        fake = engine()
        owner, other = client(fake), client(fake)
        key = owner.submit(request())

        def lost_slot():
            fake.slot = None
            return Terminal(key, 'runner-1', 'completed')

        with patch.object(fake, 'observe', lost_slot):
            receipt = owner.receipt(key)
        self.assertEqual(receipt['status'], 'uncertain')
        self.assertIsNone(receipt['result'])
        for lane in (owner, other, client(fake)):
            with self.assertRaises(ServiceError):
                lane.submit(request())
        self.assertEqual(fake.dispatches, 1)

    def test_uncertain_cancellation_expiry_and_close_fence_all_clients(self):
        for event in ('cancel', 'expire', 'close'):
            fake = engine()
            lane = client(fake)
            key = lane.submit(request())
            with self.subTest(event=event), patch.object(fake, 'cancel') as cancel:
                if event == 'cancel':
                    lane.cancel(key)
                elif event == 'expire':
                    fake.advance(1000)
                else:
                    lane.close()
                self.assertEqual(lane.receipt(key)['status'], 'uncertain')
                cancel.assert_not_called()
            fake.advance(601000)
            lane.close()
            self.assertIsNone(lane.receipt(key)['result'])
            with self.assertRaises(ServiceError):
                client(fake).submit(request())
            self.assertEqual((fake.dispatches, fake.slot), (1, key))

    def test_correlated_cancel_timeout_and_close(self):
        for event in ('cancel', 'expire', 'close'):
            fake = engine(request_cancel=True)
            lane = client(fake)
            key = lane.submit(request())
            if event == 'cancel':
                lane.cancel(key)
            elif event == 'expire':
                fake.advance(1000)
            else:
                lane.close()
            reply = lane.receipt(key)
            self.assertEqual(reply['status'], 'expired' if event == 'expire' else 'cancelled')
            self.assertIsNone(reply['result'])
            self.assertEqual(fake.cancelled_id, key)
            self.assertIsNone(fake.slot)
            if event == 'close':
                with self.assertRaises(ServiceError):
                    lane.submit(request())
            else:
                lane.submit(request())

    def test_failed_terminal_releases_only_correlated_slot(self):
        fake = engine()
        lane = client(fake)
        key = lane.submit(request())
        with patch.object(fake, 'observe', return_value=Terminal(key, 'runner-1', 'failed')):
            self.assertEqual(lane.receipt(key)['status'], 'failed')
        self.assertIsNone(lane.receipt(key)['result'])
        self.assertIsNone(fake.slot)
        self.assertEqual(fake.dispatches, 1)

    def test_lost_ack_or_invalid_terminal_never_replayed(self):
        for failure in ('begin', 'observe', 'cancel', 'wrong-id', 'runner', 'nonterminal'):
            fake = engine(request_cancel=True)
            lane = client(fake)
            begin = fake.begin

            def lost_ack(*args):
                begin(*args)
                raise TimeoutError()

            if failure == 'begin':
                with patch.object(fake, 'begin', lost_ack):
                    key = lane.submit(request())
            else:
                key = lane.submit(request())
                if failure == 'cancel':
                    with patch.object(fake, 'cancel', side_effect=TimeoutError):
                        lane.cancel(key)
                else:
                    reply = Terminal('foreign' if failure == 'wrong-id' else key,
                                     'new' if failure == 'runner' else 'runner-1',
                                     'queued' if failure == 'nonterminal' else 'completed')
                    with patch.object(fake, 'observe', return_value=reply,
                                      side_effect=TimeoutError if failure == 'observe' else None):
                        lane.receipt(key)
            with self.subTest(failure=failure):
                self.assertEqual(lane.receipt(key)['status'], 'uncertain')
                self.assertIsNone(lane.receipt(key)['result'])
                with self.assertRaises(ServiceError):
                    lane.submit(request())
                self.assertEqual((fake.slot, fake.dispatches), (key, 1))

    def test_final_checks_suppress_late_or_changed_result(self):
        for change in ('expired', 'digest', 'profile', 'residency', 'pressure', 'policy'):
            fake = engine()
            lane = client(fake)
            key = lane.submit(request())

            def response():
                if change == 'expired':
                    fake.advance(1000)
                elif change == 'digest':
                    fake.rows[0].profile['digest'] = 'sha256:' + 'b' * 64
                elif change == 'profile':
                    fake.rows[0].profile['options']['num_gpu'] += 1
                elif change == 'residency':
                    fake.rows = [replace(resident(), size_vram=0)]
                elif change == 'pressure':
                    fake.resources['psi_full_avg10'] = 11
                else:
                    fake.server_owned_policy = False
                return Terminal(key, 'runner-1', 'completed')

            with self.subTest(change=change), patch.object(fake, 'observe', response):
                reply = lane.receipt(key)
                self.assertIn(reply['status'], ('expired', 'uncertain'))
                self.assertIsNone(reply['result'])
                self.assertEqual(fake.dispatches, 1)


class MockCACT:
    """Single synthetic peer on the same FIFO. Deadline starts at enqueue."""

    def __init__(self, fake, deadline_ms):
        self.fake = fake
        self.deadline_ms = deadline_ms
        self.latencies = []
        self.local_success = self.local_timeout = self.fallback_success = 0
        self.simulated_fallback = Mock(return_value=True)
        self.pending = None

    def enqueue(self, kind):
        if self.pending is not None:
            raise AssertionError('one mock peer request at a time')
        fake = self.fake
        self.pending = (kind, fake.now_ms)
        fake.peer_until_ms = max(fake.now_ms, fake.peer_until_ms, fake.laf_until_ms) + 40

    def finish(self):
        kind, start = self.pending
        self.pending = None
        fake = self.fake
        cutoff = start + self.deadline_ms
        fake.advance(max(0, min(fake.peer_until_ms, cutoff) - fake.now_ms))
        self.latencies.append(fake.now_ms - start)
        if fake.now_ms >= cutoff:
            self.local_timeout += 1
            if kind == 'fallback-enabled' and self.simulated_fallback():
                self.fallback_success += 1
            return False
        if fake.rows != [resident()]:
            raise AssertionError('peer runner changed')
        self.local_success += 1
        return True


class ConcurrentPeerTests(unittest.TestCase):
    def setUp(self):
        socket = self.enterContext(patch('socket.socket', side_effect=AssertionError('no transport')))
        self.addCleanup(socket.assert_not_called)
        self.fake = engine(request_cancel=True)
        for method in ('start', 'stop', 'abort', 'unload', 'pull', 'reload', 'close'):
            call = self.enterContext(patch.object(self.fake, method, create=True))
            self.addCleanup(call.assert_not_called)
        self.lane = client(self.fake)

    def test_before_during_after_same_runner_and_deadline(self):
        peer = MockCACT(self.fake, deadline_ms=200)
        peer.enqueue('local')
        self.assertTrue(peer.finish())
        key = self.lane.submit(request())
        peer.enqueue('local')
        self.assertEqual(self.lane.receipt(key)['status'], 'running')
        self.assertTrue(peer.finish())
        self.assertEqual(self.lane.receipt(key)['status'], 'completed')
        self.lane.close()
        peer.enqueue('local')
        self.assertTrue(peer.finish())
        self.assertEqual(peer.latencies, [40, 140, 40])
        self.assertEqual((peer.local_success, peer.local_timeout, peer.fallback_success), (3, 0, 0))
        self.assertEqual(self.fake.rows, [resident()])
        self.assertEqual(self.fake.dispatches, 1)
        peer.simulated_fallback.assert_not_called()

    def test_starvation_and_exact_deadline_never_count_fallback_as_local(self):
        for duration in (160, 300):
            fake = engine()
            fake.duration_ms = duration
            peer = MockCACT(fake, deadline_ms=200)
            lane = client(fake)
            key = lane.submit(request())
            peer.enqueue('fallback-enabled')
            self.assertFalse(peer.finish())
            self.assertEqual(peer.latencies, [200])
            self.assertEqual((peer.local_success, peer.local_timeout, peer.fallback_success), (0, 1, 1))
            peer.simulated_fallback.assert_called_once_with()
            fake.advance(duration)
            self.assertEqual(lane.receipt(key)['status'], 'completed')
            lane.close()

    def test_local_only_warmup_pt_and_history_never_fall_back(self):
        peer = MockCACT(self.fake, deadline_ms=100)
        self.fake.duration_ms = 600
        key = self.lane.submit(request())
        for kind in ('warmup', 'pt', 'history'):
            peer.enqueue(kind)
            self.assertFalse(peer.finish())
        self.assertEqual((peer.local_success, peer.local_timeout, peer.fallback_success), (0, 3, 0))
        self.fake.advance(500)
        self.assertEqual(self.lane.receipt(key)['status'], 'completed')
        peer.enqueue('history')
        self.assertTrue(peer.finish())
        peer.simulated_fallback.assert_not_called()

    def test_laf_cancel_timeout_failure_and_close_preserve_active_peer(self):
        peer = MockCACT(self.fake, deadline_ms=200)
        for event in ('cancel', 'failure', 'close', 'timeout'):
            lane = client(self.fake)
            peer.enqueue('local')
            due = self.fake.peer_until_ms
            key = lane.submit(request())
            self.assertEqual(self.fake.laf_until_ms, due + self.fake.duration_ms)
            if event == 'cancel':
                lane.cancel(key)
            elif event == 'timeout':
                with patch.object(self.fake, 'observe', side_effect=TimeoutError):
                    self.assertEqual(lane.receipt(key)['status'], 'uncertain')
            elif event == 'failure':
                with patch.object(self.fake, 'observe', return_value=Terminal(key, 'runner-1', 'failed')):
                    self.assertEqual(lane.receipt(key)['status'], 'failed')
            else:
                lane.close()
            self.assertEqual(self.fake.peer_until_ms, due)
            self.assertTrue(peer.finish())
            self.assertIsNone(lane.receipt(key)['result'])
            lane.close()
            if event == 'timeout':
                self.assertEqual(self.fake.slot, key)
        self.assertEqual(peer.local_success, 4)
