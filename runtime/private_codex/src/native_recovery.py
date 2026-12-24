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

# Added 2026-12-24: explicit, cold native device-number recovery.
# Modified 2026-12-24: retain and verify existing pipeline pool evidence.
"""Only the observed device number can vary. Never rewrite a policy or ledger."""
from contextlib import closing, ExitStack
import fcntl
import hashlib
import os
from pathlib import Path
import re
import sqlite3
import stat
import uuid

from backend_state import FILE, LIMIT, file_identity, load_state, single_ordinary_settings, state_sha256
from codex_pipeline import LEDGER_BYTES, PipelineError, digest, packed
from common_policy import load_project_policy
from concurrency import MAXIMUM_SESSIONS
from experiments import safe_read
from pipeline_policy_migration import DB, _idle, _ledger
from private_state import _json, _private

POOL = 'pool-generation.lock'


def require(ok, code='NATIVE_RECOVERY_EVIDENCE_INVALID'):
    if not ok:
        raise PipelineError(code)


def boot_id():
    value = Path('/proc/sys/kernel/random/boot_id').read_text('ascii').strip()
    require(str(uuid.UUID(value)) == value and uuid.UUID(value).version == 4)
    return value


def filesystem_uuid(fd):
    # Linux UAPI linux/fs.h FS_IOC_GETFSUUID = _IOR(0x15, 0, struct fsuuid2).
    # Require a complete, nonzero 128-bit external UUID from the open ELF.
    raw = fcntl.ioctl(fd, 0x80111500, bytes(17))
    require(raw[0] == 16 and any(raw[1:]), 'NATIVE_FILESYSTEM_UUID_REQUIRED')
    return raw[1:].hex()


def validate_origin(binding):
    origin = binding['native_origin']
    host = binding.get('code_mode_host')
    require(type(origin) is dict and set(origin) == {'schema', 'boot_id', 'fs_uuid'}
            and type(origin['schema']) is int and origin['schema'] == 1
            and type(origin['boot_id']) is str and str(uuid.UUID(origin['boot_id'])) == origin['boot_id']
            and uuid.UUID(origin['boot_id']).version == 4
            and type(origin['fs_uuid']) is str and re.fullmatch('[0-9a-f]{32}', origin['fs_uuid'])
            and int(origin['fs_uuid'], 16) and host
            and binding['binary_identity'][0] == host['binary_identity'][0]
            and binding['binary_identity'][1] != host['binary_identity'][1])


def open_directory(stack, path):
    require(path.is_absolute() and '..' not in path.parts)
    fd = os.open('/', os.O_RDONLY | os.O_DIRECTORY)
    stack.callback(os.close, fd)
    for part in path.parts[1:]:
        fd = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
        stack.callback(os.close, fd)
        info = os.fstat(fd)
        require(info.st_uid in (0, os.getuid()) and not info.st_mode & 0o022)
    return fd


def verify_pair(binding, device=None):
    """Hold both descriptors through hashing and the final path checks."""
    host = binding.get('code_mode_host')
    require(host and host['binary'] == str(Path(binding['binary']).with_name('codex-code-mode-host')),
            'PINNED_NATIVE_PAIR_REQUIRED')
    with ExitStack() as stack:
        parent = Path(binding['binary']).parent
        directory = open_directory(stack, parent)
        files = []
        fs_uuid = binding.get('native_origin', {}).get('fs_uuid')
        for pin in (binding, host):
            path = Path(pin['binary'])
            fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
            stack.callback(os.close, fd)
            info = os.fstat(fd)
            require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_uid in (0, os.getuid())
                    and not info.st_mode & 0o022 and 4 <= info.st_size <= 512 * 1024**2
                    and os.access(path.name, os.X_OK, dir_fd=directory, follow_symlinks=False),
                    'UNSAFE_NATIVE_BINARY')
            observed = file_identity(info)
            if device is None:
                device = observed[0]
            require(observed == [device, *pin['binary_identity'][1:]], 'NATIVE_BINARY_IDENTITY_CHANGED')
            actual = filesystem_uuid(fd)
            if fs_uuid is None:
                fs_uuid = actual
            require(actual == fs_uuid, 'NATIVE_FILESYSTEM_CHANGED')
            files.append((pin, fd, observed))
        for pin, fd, identity in files:
            require(os.pread(fd, 4, 0) == b'\x7fELF', 'NATIVE_ELF_REQUIRED')
            remaining = identity[4]
            sha = hashlib.sha256()
            while remaining:
                chunk = os.read(fd, min(remaining, 1024**2))
                require(chunk, 'NATIVE_BINARY_IDENTITY_CHANGED')
                sha.update(chunk)
                remaining -= len(chunk)
            require(sha.hexdigest() == pin['binary_sha256'], 'BINARY_HASH_MISMATCH')
        require(os.path.samestat(os.fstat(directory), os.fstat(open_directory(stack, parent))))
        for pin, fd, identity in files:
            require(file_identity(os.fstat(fd)) == identity == file_identity(Path(pin['binary']).lstat()),
                    'NATIVE_BINARY_IDENTITY_CHANGED')
        return device, fs_uuid


def pin_origin(binding):
    _, fs_uuid = verify_pair(binding, binding['binary_identity'][0])
    return {'schema': 1, 'boot_id': boot_id(), 'fs_uuid': fs_uuid}


def receipt_name(boot):
    return 'codex-native-recovery-' + boot + '.json'


def read_receipt(directory, boot, binding_hash):
    try:
        fd = os.open(receipt_name(boot), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    except FileNotFoundError:
        return None
    try:
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and stat.S_IMODE(info.st_mode) == 0o600
                and info.st_uid == os.getuid() and info.st_nlink == 1 and 0 < info.st_size <= 1024)
        raw = os.read(fd, 1025)
        require(len(raw) == info.st_size and file_identity(info) == file_identity(os.fstat(fd))
                == file_identity(os.stat(receipt_name(boot), dir_fd=directory, follow_symlinks=False)))
        record = _json(raw)
        require(type(record) is dict and set(record) == {'plan', 'plan_sha256'})
        plan = record['plan']
        require(type(plan) is dict and set(plan) == {'schema', 'binding_sha256', 'boot_id', 'device',
                                                    'idle_sha256', 'ledger', 'pool_sha256'}
                and type(plan['schema']) is int and plan['schema'] == 2 and plan['boot_id'] == boot
                and plan['binding_sha256'] == binding_hash and type(plan['device']) is int and plan['device'] > 0
                and type(plan['ledger']) is list and len(plan['ledger']) == 2
                and all(type(n) is int and n > 0 for n in plan['ledger'])
                and type(plan['idle_sha256']) is str and re.fullmatch('[a-f0-9]{64}', plan['idle_sha256'])
                and type(plan['pool_sha256']) is str and re.fullmatch('[a-f0-9]{64}', plan['pool_sha256'])
                and digest(plan) == record['plan_sha256'] and packed(record).encode() == raw)
        return record
    finally:
        os.close(fd)


def pipeline_settings(project, state, raw):
    """Use the target prefix even if the operator imported another copy of scheduler."""
    import scheduler
    selected = state.get('scheduler')
    if selected is not None:
        require('profile' in selected, 'EXTERNAL_RESOURCE_STATE_UNVERIFIED')
        value = single_ordinary_settings(selected, project, codex_pipeline=True)
        return scheduler.bind_generation(value, raw)
    stock = _json(safe_read(str(project), 'scheduler-config.json', LIMIT, private=True))
    require(type(stock) is dict and 'resource_admission' not in stock, 'EXTERNAL_RESOURCE_STATE_UNVERIFIED')
    runner = _json(safe_read(str(project), 'resource-limits.json', LIMIT, private=True))
    require(type(runner) is dict)
    return scheduler.validate_configuration(stock, runner_policy=runner, codex_pipeline=True)


def existing_lock(stack, parent, name, *, shared=False):
    fd = os.open(name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=parent)
    stack.callback(os.close, fd)
    info = os.fstat(fd)
    require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
            and stat.S_IMODE(info.st_mode) == 0o600 and info.st_nlink == 1)
    fcntl.flock(fd, (fcntl.LOCK_SH if shared else fcntl.LOCK_EX) | fcntl.LOCK_NB)
    return fd


def pool_evidence(root, directory, leases, fd, raw, settings=None):
    state, current = load_state(root, dir_fd=directory)
    require(current == raw)
    expected = pipeline_settings(root.parent.parent, state, raw)
    require(settings is None or settings == expected, 'NATIVE_RECOVERY_POOL_MISMATCH')
    info = os.fstat(fd)
    require(0 < info.st_size <= 4096 and info.st_nlink == 1 and info.st_uid == os.getuid()
            and stat.S_IMODE(info.st_mode) == 0o600, 'NATIVE_RECOVERY_POOL_INVALID')
    data = os.pread(fd, 4097, 0)
    require(len(data) == info.st_size, 'NATIVE_RECOVERY_POOL_CHANGED')
    try:
        value = _json(data)
    except (ValueError, RecursionError) as error:
        raise PipelineError('NATIVE_RECOVERY_POOL_INVALID') from error
    require(type(value) is dict and type(value.get('schema_version')) is int
            and type(value.get('maximum_sessions')) is int
            and value == {'schema_version': 1, 'generation': expected['pool_generation'],
                          'maximum_sessions': expected['maximum_sessions']},
            'NATIVE_RECOVERY_POOL_MISMATCH')
    with ExitStack() as check:
        require(os.path.samestat(os.fstat(leases), os.fstat(open_directory(check, root / 'leases')))
                and stat.S_IMODE(os.fstat(leases).st_mode) == 0o700 and os.fstat(leases).st_uid == os.getuid()
                and file_identity(info) == file_identity(os.fstat(fd))
                == file_identity(os.stat(POOL, dir_fd=leases, follow_symlinks=False)),
                'NATIVE_RECOVERY_POOL_CHANGED')
    return digest({'identity': file_identity(info), 'sha256': hashlib.sha256(data).hexdigest()})


def receipt_pool(stack, root, directory, leases, raw, record, settings=None):
    fd = existing_lock(stack, leases, POOL, shared=True)

    def check():
        require(pool_evidence(root, directory, leases, fd, raw, settings) == record['plan']['pool_sha256'],
                'NATIVE_RECOVERY_POOL_CHANGED')

    check()
    return check


def retain_recovered_pool(stack, root, settings):
    """Called under daemon and admission leases, before ordinary idle adoption."""
    state, raw = load_state(root)
    binding = (state or {}).get('codex')
    if not binding or 'native_origin' not in binding:
        return False
    boot = boot_id()
    with ExitStack() as quiet:
        directory = open_directory(quiet, root)
        record = read_receipt(directory, boot, state_sha256(raw))
        if record is None:
            for pin in (binding, binding['code_mode_host']):
                require(file_identity(Path(pin['binary']).lstat())[0] == pin['binary_identity'][0],
                        'NATIVE_BINARY_IDENTITY_CHANGED')
            return False
        # Retain just the shared generation lease for the daemon lifetime.
        # Never open it with O_CREAT or pass it to the idle generation writer.
        leases = open_directory(quiet, root / 'leases')
        check = receipt_pool(stack, root, directory, leases, raw, record, settings)
        existing_lock(quiet, directory, 'runner.lock')
        for number in range(MAXIMUM_SESSIONS):
            existing_lock(quiet, leases, f'slot-{number}.lock')
        require(read_receipt(directory, boot, state_sha256(raw)) == record)
        check()
    return True


def verify_executor(root, binding, raw):
    boot = boot_id()
    with ExitStack() as stack:
        directory = open_directory(stack, root)
        record = read_receipt(directory, boot, state_sha256(raw))
        device = binding['binary_identity'][0]
        if record is not None:
            require(boot != binding['native_origin']['boot_id'] and record['plan']['device'] != device)
            leases = open_directory(stack, root / 'leases')
            check_pool = receipt_pool(stack, root, directory, leases, raw, record)
            device = record['plan']['device']
            # Pipeline initializes a missing DB. A recovered executor must
            # still have the same ledger, whose contents can advance normally.
            _private(root / DB, 8 * 1024**2)
            info = os.stat(DB, dir_fd=directory, follow_symlinks=False)
            require(info.st_size > 0 and file_identity(info)[:2] == record['plan']['ledger'],
                    'NATIVE_RECOVERY_LEDGER_CHANGED')
        verify_pair(binding, device)
        require(os.path.samestat(os.fstat(directory), os.fstat(open_directory(stack, root)))
                and load_state(root, dir_fd=directory)[1] == raw
                and read_receipt(directory, boot, state_sha256(raw)) == record)
        if record is not None:
            check_pool()


def cold_files(stack, root, directory, raw):
    """Take existing leases only. Never create evidence of a prior daemon."""
    leases = open_directory(stack, root / 'leases')
    require(stat.S_IMODE(os.fstat(leases).st_mode) == 0o700 and os.fstat(leases).st_uid == os.getuid())
    locks = []
    names = ['admission.lock', POOL, 'pool-daemon.lock']
    names.extend(f'slot-{i}.lock' for i in range(MAXIMUM_SESSIONS))
    for parent, name in [(directory, 'daemon.lock'), (directory, 'runner.lock')] + [(leases, n) for n in names]:
        fd = existing_lock(stack, parent, name)
        if name == POOL:
            pool_fd = fd
        locks.append((parent, name, fd))

    def snapshot():
        with ExitStack() as check:
            for path, fd in ((root, directory), (root / 'leases', leases)):
                require(os.path.samestat(os.fstat(fd), os.fstat(open_directory(check, path))))
        for parent, name, fd in locks:
            require(os.path.samestat(os.fstat(fd), os.stat(name, dir_fd=parent, follow_symlinks=False)))
        excluded = ['codex-pipeline-executor.json', 'codex-pipeline-policy.json',
                    'poc-services-state.json', 'poc-services.lock']
        excluded.extend(name + suffix for name in (DB, 'tasks.sqlite') for suffix in ('-wal', '-shm', '-journal'))
        for name in excluded:
            try:
                os.stat(name, dir_fd=directory, follow_symlinks=False)
            except FileNotFoundError:
                continue
            raise PipelineError('NATIVE_RECOVERY_CONFLICT')
        identities = {}
        for name in (DB, 'tasks.sqlite', FILE, 'codex-pipeline-cleanup.json'):
            _private(root / name, 8 * 1024**2)
            identities[name] = file_identity(os.stat(name, dir_fd=directory, follow_symlinks=False))
        identities[POOL] = pool_evidence(root, directory, leases, pool_fd, raw)
        return identities

    return snapshot


def read_transaction(stack, path):
    # Opening a WAL database can create side files even with mode=ro.
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        header = os.read(fd, 20)
        require(header[:16] == b'SQLite format 3\0' and header[18:20] == b'\x01\x01')
    finally:
        os.close(fd)
    conn = stack.enter_context(closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=0)))
    conn.execute('PRAGMA trusted_schema=OFF')
    conn.execute('BEGIN')
    require(conn.execute('PRAGMA journal_mode').fetchone() == ('delete',)
            and conn.execute('PRAGMA quick_check(1)').fetchone() == ('ok',))
    return conn


def idle_ledger(stack, root, binding):
    ordinary = read_transaction(stack, root / 'tasks.sqlite')
    require(ordinary.execute('PRAGMA user_version').fetchone() == (3,)
            and ordinary.execute('SELECT schema_version FROM scheduler_state WHERE id=1').fetchone() == (1,))
    for name in ('tasks', 'executions', 'scheduler_dispatches'):
        require(ordinary.execute('SELECT 1 FROM ' + name + ' LIMIT 1').fetchone() is None,
                'NATIVE_RECOVERY_ORDINARY_WORK')
    conn = read_transaction(stack, root / DB)
    # Only the bootstrap ledger is supported. Even a pending migration table
    # or a second ledger row is ambiguous here.
    require(conn.execute('SELECT type,name FROM sqlite_master LIMIT 2').fetchall() == [('table', 'ledger')]
            and conn.execute('PRAGMA table_info(ledger)').fetchall() == [
                (0, 'id', 'INTEGER', 0, None, 1), (1, 'body', 'TEXT', 1, None, 0)]
            and conn.execute('PRAGMA user_version').fetchone() == (0,)
            and conn.execute('SELECT id,typeof(body),length(CAST(body AS BLOB)) <= ? FROM ledger LIMIT 2',
                             (LEDGER_BYTES,)).fetchall() == [(1, 'text', 1)])
    ledger = _ledger(conn)
    require(set(ledger) == {'policy_hash', 'threads', 'tasks', 'ops', 'events'})
    common = load_project_policy(root.parent.parent).sha256
    require(ledger['policy_hash'] == digest({'policy': binding['policy'], 'common': common}),
            'PIPELINE_POLICY_CHANGED')
    _idle(root, ledger, stopped=True)
    require(all(op['status'] in ('SUCCEEDED', 'FAILED') for op in ledger['ops'].values())
            and all(t['active_task'] is None and t['id'] == key for key, t in ledger['threads'].items())
            and all(t['id'] == key and t['thread_id'] in ledger['threads'] and 'resource_token' not in t
                    and not any(t.get(k) for k in ('provider_feedback_pending', 'provider_error_pending',
                                                  'provider_feedback_uncertain', 'provider_error_uncertain'))
                    for key, t in ledger['tasks'].items()), 'NATIVE_RECOVERY_UNCERTAIN')
    return digest(ledger)


def recover(root, directory, *, binding_sha256, sha256, code_mode_host_sha256, plan_sha256, dry_run):
    """Publish a boot-local authorization after reviewing a cold, immutable plan."""
    state, raw = load_state(root, dir_fd=directory)
    require(state and state['schema'] == 2 and state.get('codex') and 'native_origin' in state['codex'],
            'NATIVE_ORIGIN_REQUIRED')
    binding = state['codex']
    require(binding_sha256 == state_sha256(raw) and sha256 == binding['binary_sha256']
            and code_mode_host_sha256 == binding['code_mode_host']['binary_sha256'], 'NATIVE_PIN_MISMATCH')
    require(not state.get('scheduler') or 'profile' in state['scheduler'], 'EXTERNAL_RESOURCE_STATE_UNVERIFIED')
    boot = boot_id()
    require(boot != binding['native_origin']['boot_id'], 'NATIVE_REBOOT_REQUIRED')
    with ExitStack() as stack:
        snapshot = cold_files(stack, root, directory, raw)
        before = snapshot()
        try:
            ledger = idle_ledger(stack, root, binding)
        except (sqlite3.Error, KeyError, TypeError, AttributeError, IndexError) as error:
            raise PipelineError('NATIVE_RECOVERY_LEDGER_UNCONFIRMED') from error
        device, _ = verify_pair(binding)
        require(device > 0 and device != binding['binary_identity'][0], 'NATIVE_DEVICE_DRIFT_REQUIRED')
        plan = {'schema': 2, 'binding_sha256': binding_sha256, 'boot_id': boot, 'device': device,
                'pool_sha256': before[POOL],
                'ledger': before[DB][:2],
                'idle_sha256': digest({'files': before, 'ledger': ledger})}
        record = {'plan': plan, 'plan_sha256': digest(plan)}
        prior = read_receipt(directory, boot, binding_sha256)
        if prior is not None:
            require(prior == record, 'NATIVE_RECOVERY_RECEIPT_CONFLICT')
        result = {'status': 'already_recovered' if prior else 'planned', 'plan_sha256': digest(plan),
                  'old_device': binding['binary_identity'][0], 'new_device': device,
                  'ledger_sha256': ledger, 'pool_sha256': before[POOL],
                  'services_started': False, 'execution_ready': False}
        if not dry_run:
            require(plan_sha256 == digest(plan), 'NATIVE_RECOVERY_PLAN_CHANGED')
        if not dry_run and prior is None:
            # No named staging file, overwrite, rollback or replay after a crash.
            fd = os.open('.', os.O_TMPFILE | os.O_RDWR, 0o600, dir_fd=directory)
            stack.callback(os.close, fd)
            data = packed(record).encode()
            require(os.write(fd, data) == len(data) and stat.S_IMODE(os.fstat(fd).st_mode) == 0o600)
            os.fsync(fd)
            verify_pair(binding, device)
        require(boot_id() == boot and load_state(root, dir_fd=directory)[1] == raw
                and read_receipt(directory, boot, binding_sha256) == prior and snapshot() == before,
                'NATIVE_RECOVERY_STATE_CHANGED')
        if not dry_run and prior is None:
            os.link('/proc/self/fd/' + str(fd), receipt_name(boot), dst_dir_fd=directory, follow_symlinks=True)
            os.fsync(directory)
            require(read_receipt(directory, boot, binding_sha256) == record and snapshot() == before)
            result['status'] = 'recovered'
        return result
