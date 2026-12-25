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


# Added 2026-12-25 for isolated, synthetic shared-engine verification.

"""A clock-driven client contract. There is deliberately no provider binding."""

from copy import deepcopy
from dataclasses import dataclass
from threading import Lock

from .core import Job, ServiceError, check_resources, validate_request
from .core_backends import configured_profiles


@dataclass(frozen=True)
class Resident:
    engine: str
    runner_generation: str
    policy: str
    profile: dict
    size_vram: int

    def validate(self):
        for value in (self.engine, self.runner_generation, self.policy):
            if type(value) is not str or not 1 <= len(value) <= 128 or not value.isascii() or not value.strip():
                raise ServiceError('missing resident identity')
        configured_profiles([self.profile])
        if self.profile['options']['num_gpu'] <= 0 or type(self.size_vram) is not int or self.size_vram <= 0:
            raise ServiceError('positive GPU residency required')


@dataclass(frozen=True)
class Terminal:
    request_id: str
    runner_generation: str
    status: str


class SyntheticEngine:
    """Memory-only fixture. All times are synthetic milliseconds from enqueue."""

    def __init__(self, resident, resources, *, atomic_existing_only, request_cancel=False):
        self.lock = Lock()
        self.rows = [deepcopy(resident)]
        self.atomic_existing_only = atomic_existing_only
        self.server_owned_policy = True
        self.selector_fallback = False
        self.request_cancel = request_cancel
        self.resources = dict(resources)
        self.baseline = dict(resources)
        self.admitted = True
        self.fault = False
        self._now_ms = 0
        self.peer_until_ms = 0
        self.duration_ms = 100
        self.laf_until_ms = 0
        self.slot = None
        # Separate admission claim and sticky fence from the simulated worker slot.
        self.claimed_id = None
        self.fenced = False
        self.dispatches = 0
        self.cancelled_id = None
        self.safety()

    @property
    def now_ms(self):
        return self._now_ms

    def advance(self, milliseconds):
        if type(milliseconds) is not int or milliseconds < 0:
            raise ValueError('nonnegative clock step required')
        self._now_ms += milliseconds

    def safety(self):
        sample = self.resources
        try:
            if self.fault or self.admitted is not True:
                raise ServiceError('synthetic admission refused')
            for key in ('mem_available', 'vram_total', 'vram_used', 'swap_used', 'pswpin', 'pswpout'):
                if type(sample.get(key)) is not int or sample[key] < 0:
                    raise ServiceError('invalid resource observation')
            psi = sample.get('psi_full_avg10')
            if (type(psi) not in (int, float) or not 0 <= psi <= 100
                    or any(sample[k] < self.baseline[k] for k in ('pswpin', 'pswpout'))
                    or sample['vram_total'] != self.baseline['vram_total']):
                raise ServiceError('unconfirmed resource observation')
            check_resources(sample, self.baseline)
        except Exception:
            self.fault = True
            raise

    def matches(self, expected):
        if (self.atomic_existing_only is not True or self.server_owned_policy is not True
                or self.selector_fallback is not False or type(self.rows) is not list
                or len(self.rows) != 1 or type(self.rows[0]) is not Resident):
            return False
        row = self.rows[0]
        row.validate()
        return row == expected and row.size_vram <= self.resources['vram_used']

    def available(self):
        return not self.fenced and self.claimed_id is None and self.slot is None

    def owns(self, request_id):
        return not self.fenced and self.claimed_id == request_id and self.slot == request_id

    def begin(self, expected, job):
        # The caller holds the same lock through compare and claim. Expected
        # options and policy are predicates only. They never configure a runner.
        self.safety()
        if (not self.available() or not self.matches(expected)
                or self.now_ms >= round(job.deadline * 1000)):
            raise ServiceError('atomic resident claim refused')
        self.claimed_id = job.id
        self.slot = job.id
        self.dispatches += 1
        self.laf_until_ms = max(self.now_ms, self.peer_until_ms) + self.duration_ms

    def observe(self):
        if self.now_ms < self.laf_until_ms:
            return None
        return Terminal(self.slot, self.rows[0].runner_generation, 'completed')

    def cancel(self, request_id):
        if self.request_cancel is True and self.owns(request_id):
            self.cancelled_id = request_id
            self.laf_until_ms = self.now_ms
            return Terminal(request_id, self.rows[0].runner_generation, 'cancelled')


class SharedMockClient:
    """One LAF request, no wait queue. Only the submitting client owns its receipt."""

    def __init__(self, engine, expected, *, shared=False):
        if shared is not True or type(engine) is not SyntheticEngine or type(expected) is not Resident:
            raise ServiceError('shared mode requires the explicit synthetic contract')
        self._engine = engine
        self._expected = deepcopy(expected)
        self._expected.validate()
        with engine.lock:
            self._preflight()
        self._jobs = {}
        self._closed = False

    def _preflight(self):
        self._engine.safety()
        if not self._engine.matches(self._expected):
            raise ServiceError('atomic shared residency unconfirmed')

    def submit(self, body):
        engine = self._engine
        created = engine.now_ms / 1000
        model, messages, limit, timeout = validate_request(body, (self._expected.profile['id'],))
        with engine.lock:
            if self._closed or not engine.available():
                raise ServiceError('LAF slot unavailable')
            self._jobs = {key: job for key, job in self._jobs.items()
                          if not job.done.is_set() or created - job.created <= 600}
            if len(self._jobs) >= 128:
                raise ServiceError('receipt capacity reached')
            self._preflight()
            job = Job(model, messages, limit, created + timeout, created=created)
            before_dispatch = engine.dispatches
            try:
                engine.begin(self._expected, job)
                if not engine.owns(job.id):
                    self._finish(job, 'uncertain')
                else:
                    job.status = 'running'
            except Exception:
                if engine.available() and engine.dispatches == before_dispatch:
                    raise
                self._finish(job, 'uncertain')
            finally:
                job.messages = []
            self._jobs[job.id] = job
            return job.id

    def _finish(self, job, status):
        if not self._engine.owns(job.id):
            status = 'uncertain'
        job.status = status
        if status == 'completed':
            job.result = {'content': 'synthetic', 'finish_reason': 'stop'}
        elif status == 'uncertain':
            job.error = 'LAF terminal unconfirmed, slot fenced'
        else:
            job.error = status
        if status == 'uncertain':
            self._engine.fenced = True
        else:
            self._engine.slot = None
            self._engine.claimed_id = None
        job.done.set()

    def _update(self, job, cancel):
        engine = self._engine
        if job.done.is_set():
            return
        if not engine.owns(job.id):
            self._finish(job, 'uncertain')
            return
        try:
            self._preflight()
        except Exception:
            reason = 'failed'
        else:
            if engine.now_ms >= round(job.deadline * 1000):
                reason = 'expired'
            elif cancel:
                reason = 'cancelled'
            else:
                reason = None
        try:
            if reason:
                reply = engine.cancel(job.id) if engine.request_cancel is True else None
            else:
                reply = engine.observe()
                if reply is None:
                    return
            if (not engine.owns(job.id) or type(reply) is not Terminal or reply.request_id != job.id
                    or reply.runner_generation != self._expected.runner_generation
                    or reply.status not in ('completed', 'failed', 'cancelled')):
                self._finish(job, 'uncertain')
                return
            if reason is None:
                self._preflight()
                if engine.now_ms >= round(job.deadline * 1000):
                    reason = 'expired'
            self._finish(job, reason or reply.status)
        except Exception:
            self._finish(job, 'uncertain')

    def receipt(self, request_id):
        with self._engine.lock:
            job = self._jobs[request_id]
            self._update(job, False)
            return deepcopy(job.public())

    def cancel(self, request_id):
        with self._engine.lock:
            self._update(self._jobs[request_id], True)

    def close(self):
        with self._engine.lock:
            self._closed = True
            for job in self._jobs.values():
                self._update(job, True)
