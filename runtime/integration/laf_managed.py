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

# Added 2027-01-01: private, offline managed generation evidence only.
# Modified 2027-01-02: separate, externally anchored two-generation owner journal.
# Modified 2027-01-02: v3 one-shot, offline qualification of selected metadata.
"""Denied generations. Only fresh v3 journals support owner-qualify-v3."""
import argparse
from contextlib import contextmanager, ExitStack
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import time

import laf_bootstrap as boot

boot._operator_imports()
from backend_state import FILE, file_identity, load_state, state_sha256
from common_policy import load_project_policy
from native_recovery import existing_lock
from runtime_scope import MANAGED_ROOT, MANAGED_DENIAL, require_unmanaged, runtime_path

RUNTIME = Path('runtime/private_codex/.runtime/main')
LOCK = 'common.lock'
MAX_GENERATIONS = 125  # bounded inventory plus three control files


def _require(condition):
    if not condition:
        raise ValueError('Managed generation evidence unavailable')


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def _digest(value):
    return state_sha256(_canonical(value))


def _file(parent, name, limit=4096):
    fd = os.open(name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=parent)
    try:
        info = os.fstat(fd)
        _require(stat.S_ISREG(info.st_mode) and stat.S_IMODE(info.st_mode) == 0o600
                 and info.st_uid == os.getuid() and info.st_nlink == 1
                 and info.st_dev == os.fstat(parent).st_dev and info.st_size <= limit)
        raw = os.pread(fd, limit + 1, 0)
        identity = file_identity(info)
        _require(len(raw) == info.st_size and identity == file_identity(os.fstat(fd))
                 == file_identity(os.stat(name, dir_fd=parent, follow_symlinks=False)))
        return raw, _digest([identity, state_sha256(raw)])
    finally:
        os.close(fd)


def _owner_pin(path, directory, lock, *, preparing=False):
    boot.same_directory(path, directory)
    info = os.fstat(directory)
    _require(info.st_uid == os.getuid() and stat.S_IMODE(info.st_mode) == 0o700)
    # A pending journal or unknown control file makes the phase ambiguous.
    count = 0
    with os.scandir(directory) as entries:
        for entry in entries:
            if entry.name not in (LOCK, 'selector.json', 'receipt.json'):
                count += 1
                _require(count <= MAX_GENERATIONS and re.fullmatch('[0-9a-f]{32}', entry.name))
                child = entry.stat(follow_symlinks=False)
                _require(stat.S_ISDIR(child.st_mode) and child.st_uid == info.st_uid
                         and child.st_dev == info.st_dev and stat.S_IMODE(child.st_mode) == 0o700)
    _require(not preparing or count < MAX_GENERATIONS)
    raw, pin = _file(directory, LOCK, 0)
    _require(not raw and file_identity(os.fstat(lock)) ==
             file_identity(os.stat(LOCK, dir_fd=directory, follow_symlinks=False)))
    return _digest([str(path), info.st_dev, info.st_ino, info.st_uid, pin])


@contextmanager
def _owner(prefix, *, create=False, shared=True):
    # Only a new directory can acquire a new lock. Never repair a missing lock.
    _require(sys.version_info >= (3, 12))
    require_unmanaged(boot.PACKAGE)
    root = prefix.parent
    _require(root.name == MANAGED_ROOT and prefix.parts.count(MANAGED_ROOT) == 1
             and re.fullmatch('[0-9a-f]{32}', prefix.name))
    boot.safe_path(root, new=create)
    with ExitStack() as stack:
        parent = boot.protected_directory(root.parent)
        stack.callback(os.close, parent)
        if create:
            os.mkdir(root.name, 0o700, dir_fd=parent)
            created = os.stat(root.name, dir_fd=parent, follow_symlinks=False)
        directory = boot.open_directory_at(parent, root.name)
        stack.callback(os.close, directory)
        boot.same_directory(root, directory)
        _require(os.fstat(directory).st_dev == os.fstat(parent).st_dev)
        if create:
            _require(file_identity(created) == file_identity(os.fstat(directory)))
            boot.write_file(boot.NewTree(directory), LOCK, b'')
            os.fsync(directory)
            os.fsync(parent)
        lock = existing_lock(stack, directory, LOCK, shared=shared)
        pin = _owner_pin(root, directory, lock, preparing=not shared)
        yield directory, pin
        _require(_owner_pin(root, directory, lock) == pin)


def _payload():
    # No independent public service or standalone public Router in a denied copy.
    payload = {name: data for name, data in boot.source_snapshot().items()
               if name.startswith(('integration/', 'private_codex/'))}
    launcher = boot.read_source(boot.PACKAGE / 'launcher.py')
    hashes = {name: state_sha256(data) for name, data in payload.items()}
    hashes['launcher.py'] = state_sha256(launcher)
    return payload, launcher, _digest(hashes)


def _source(prefix, owner):
    payload, launcher, digest = _payload()
    marker = dict(schema=3, profile='managed-generation', owner_pin=owner,
                  generation=prefix.name, source_sha256=digest)
    return payload, launcher, marker


def _expected(source):
    payload, launcher, marker = source
    expected = {'runtime/' + key: data for key, data in payload.items()}
    expected['launcher.py'] = launcher
    expected['plugin.json'] = (json.dumps(marker, indent=2) + '\n').encode()
    expected[str(MANAGED_DENIAL)] = expected['plugin.json']
    for name in ('LICENSE', 'NOTICE'):
        expected[name] = boot.read_source(boot.PACKAGE / name)
    expected['runtime/private_codex/config/policy.json'] = (json.dumps(boot.policy_selection(), indent=2) + '\n').encode()
    expected[str(RUNTIME / FILE)] = (json.dumps(
        {'schema': 1, 'unconfigured': list(boot.BACKENDS)}, indent=2) + '\n').encode()
    return expected


def _generation(directory, prefix, source):
    expected = _expected(source)
    marker = source[2]

    # Enumerate only the exact fresh layout. No traversal of unexpected state.
    children = {}
    for path in [*map(Path, expected), RUNTIME / 'logs', Path('receipts'), Path('workspace')]:
        for node in (path, *path.parents):
            if node != Path('.'):
                children.setdefault(node.parent, set()).add(node.name)
        if str(path) not in expected:
            children[path] = set()
    pins = {}
    device = os.fstat(directory).st_dev

    def visit(fd, path):
        info = os.fstat(fd)
        _require(info.st_dev == device)
        pins[str(path)] = file_identity(info)
        names = children[path]
        with os.scandir(fd) as entries:
            for entry in entries:
                _require(entry.name in names)
        for name in sorted(names):
            child = path / name
            if child in children:
                nested = boot.open_directory_at(fd, name)
                try:
                    visit(nested, child)
                    _require(pins[str(child)] == file_identity(os.stat(name, dir_fd=fd, follow_symlinks=False)))
                finally:
                    os.close(nested)
            else:
                key = str(child)
                raw, pins[key] = _file(fd, name, len(expected[key]))
                _require(raw == expected[key])
        _require(pins[str(path)] == file_identity(os.fstat(fd)))

    with ExitStack() as stack:
        base = boot.open_directory_at(directory, prefix.name)
        stack.callback(os.close, base)
        boot.same_directory(prefix, base)
        visit(base, Path('.'))
        project = prefix / 'runtime/private_codex'
        runtime = runtime_path(prefix / RUNTIME, project_root=project)
        state_fd = boot.open_directory_at(base, RUNTIME)
        stack.callback(os.close, state_fd)
        _, raw = load_state(runtime, dir_fd=state_fd)
        _require(raw == expected[str(RUNTIME / FILE)])
        _require(load_project_policy(project).sha256 == boot.POLICY_SHA256)
        boot.same_directory(prefix, base)
    return dict(schema=1, owner_pin=marker['owner_pin'], generation=prefix.name,
                generation_pin=_digest(pins))


def prepare(prefix, *, owner_pin=None):
    """Omitting the owner pin requires a NEW common root, never adoption."""
    prefix = Path(prefix)
    with _owner(prefix, create=owner_pin is None, shared=False) as (directory, owner):
        _require(owner_pin is None or owner_pin == owner)
        source = _source(prefix, owner)
        boot._prepare_prefix(prefix, managed=(directory, source))
        evidence = _generation(directory, prefix, source)
        os.fsync(directory)
    return dict(status='prepared', execution_ready=False, evidence=evidence)


def _selection(directory, evidence, receipt_pin):
    # Canonical exact bytes also reject duplicate fields, bool-as-int and aliases.
    selector, selected_pin = _file(directory, 'selector.json')
    receipt, current_pin = _file(directory, 'receipt.json')
    _require(current_pin == receipt_pin and selector == _canonical(evidence)
             and receipt == _canonical(dict(evidence, phase='COMMITTED', selector_pin=selected_pin)))
    return selected_pin, current_pin


def preflight(prefix, *, receipt_pin):
    """The external receipt pin is a reviewed input, never discovered or renewed."""
    result = dict(status='blocked', execution_ready=False, selector_verified=False,
                  code='MANAGED_EVIDENCE_UNVERIFIED')
    try:
        prefix = Path(prefix)
        with _owner(prefix) as (directory, owner):
            source = _source(prefix, owner)
            evidence = _generation(directory, prefix, source)
            selection = _selection(directory, evidence, receipt_pin)
            _require(_generation(directory, prefix, source) == evidence)
            _require(_selection(directory, evidence, receipt_pin) == selection)
            _require(_source(prefix, owner) == source)
    except (OSError, ValueError, RuntimeError, SyntaxError):
        return result
    return dict(result, selector_verified=True, code='MANAGED_EXECUTION_DISABLED')


# The exact control directory also fences v1 _owner_pin.
CONTROLS = {2: 'control-v2', 3: 'control-v3'}


def _inventory(fd, names):
    remaining = set(names)
    with os.scandir(fd) as entries:
        for entry in entries:
            _require(entry.name in remaining)
            remaining.remove(entry.name)
    _require(not remaining)


def _owner_source():
    require_unmanaged(boot.PACKAGE)
    payload, launcher, digest = _payload()
    _require('integration/laf_managed.py' in payload)
    for path in [*(boot.RUNTIME / name for name in payload),
                 *(boot.PACKAGE / name for name in ('launcher.py', 'LICENSE', 'NOTICE'))]:
        info = path.lstat()
        _require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1)
    notices = [state_sha256(boot.read_source(boot.PACKAGE / name)) for name in ('LICENSE', 'NOTICE')]
    return payload, launcher, _digest([digest, *notices])


def _directory(stack, parent, name, new):
    if new:
        os.mkdir(name, 0o700, dir_fd=parent)
    before = os.stat(name, dir_fd=parent, follow_symlinks=False)
    fd = boot.open_directory_at(parent, name)
    stack.callback(os.close, fd)
    _require(file_identity(before) == file_identity(os.fstat(fd))
             and before.st_dev == os.fstat(parent).st_dev)
    if new:
        _inventory(fd, ())
        os.fsync(fd)
        os.fsync(parent)
    return fd


def _issue(parent, name, raw):
    _require(len(raw) <= 4096)
    fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=parent)
    try:
        boot._write_all(fd, raw)
        os.fsync(fd)
        info = os.fstat(fd)
        os.fsync(parent)
        record = _file(parent, name)
        _require(record == (raw, _digest([file_identity(info), state_sha256(raw)])))
        return record
    finally:
        os.close(fd)


def _candidate(root, prefix, source):
    # No rollback of a partial preparation. No setup or activation options.
    with ExitStack() as stack:
        base = _directory(stack, root, prefix.name, True)
        tree = boot.NewTree(os.dup(base))
        try:
            for path, raw in _expected(source).items():
                boot.make_directory(tree, Path(path).parent)
                boot.write_file(tree, path, raw)
            for path in (RUNTIME / 'logs', 'receipts', 'workspace'):
                boot.make_directory(tree, path)
            tree.verify()
            for fd in reversed(list(tree.directories.values())):
                os.fsync(fd)
            os.fsync(root)
        finally:
            tree.close()


class _Journal:
    """One open common lock. Only acknowledged pins can start another step."""

    def __init__(self, stack, args, *, retained_lock=None):
        self.args = args
        self.control_name = CONTROLS[args.version]
        new = args.action == 'owner-prepare'
        self.prefixes = (args.first, args.second)
        root = args.first.parent
        _require(root.name == MANAGED_ROOT and root.parts.count(MANAGED_ROOT) == 1
                 and args.second.parent == root and args.first != args.second
                 and all(re.fullmatch('[0-9a-f]{32}', p.name) for p in self.prefixes)
                 and MANAGED_ROOT not in args.anchor.parts and not root.is_relative_to(args.anchor))
        parents = {}
        for path in (root, args.anchor):
            _require(path.anchor == '/' and not path.is_relative_to(boot.PACKAGE))
            boot.safe_path(path, new=new)
            parent = boot.protected_directory(path.parent)
            stack.callback(os.close, parent)
            _require(os.fstat(parent).st_uid == os.getuid())
            parents[path] = parent
        require_unmanaged(boot.PACKAGE, root.parent, args.anchor.parent)
        if new:
            _require(_owner_source()[2] == args.source_pin)

        def external(path):
            boot.same_directory(path.parent, parents[path])
            return _directory(stack, parents[path], path.name, new)

        self.root = external(root)
        self.control = _directory(stack, self.root, self.control_name, new)
        if new:
            created = _issue(self.root, LOCK, b'')
        if retained_lock is None:
            self.lock = existing_lock(stack, self.root, LOCK, shared=args.action == 'owner-inspect')
        else:
            _require(args.version == 3 and args.action == 'verify-claim')
            self.lock = retained_lock  # The parent's open description, checked by identity().
        if new:
            boot.same_directory(root, self.root)
            _require(_file(self.root, LOCK, 0) == created)
        self.anchor = external(args.anchor)
        self.owner = self.identity()
        self.records = {self.control: {}, self.anchor: {}}
        self.stamps = self.directory_stamps()
        if new:
            _inventory(self.root, (LOCK, self.control_name))
            _inventory(self.control, ())
            _inventory(self.anchor, ())
        else:
            _require(self.current_pin(args.receipt_pin) == args.current_pin)
        self.evidence = self.generations(new)
        if not new:
            _require([g['generation_pin'] for g in self.evidence] == [args.first_pin, args.second_pin])
        self.root_stamp = file_identity(os.fstat(self.root))
        self.operations = set()

    def identity(self):
        root = self.args.first.parent
        identities = []
        for path, fd in ((root, self.root), (root / self.control_name, self.control), (self.args.anchor, self.anchor)):
            boot.same_directory(path, fd)
            info = os.fstat(fd)
            _require(info.st_uid == os.getuid() and stat.S_IMODE(info.st_mode) == 0o700)
            identities.append([str(path), info.st_dev, info.st_ino, info.st_uid])
        _, lock_pin = _file(self.root, LOCK, 0)
        _require(file_identity(os.fstat(self.lock)) ==
                 file_identity(os.stat(LOCK, dir_fd=self.root, follow_symlinks=False)))
        return _digest([self.args.version, identities, lock_pin])

    def directory_stamps(self):
        return {fd: file_identity(os.fstat(fd)) for fd in self.records}

    def generations(self, new=False):
        payload, launcher, digest = _owner_source()
        _require(digest == self.args.source_pin)
        evidence = []
        for prefix in self.prefixes:
            marker = dict(schema=3, profile='managed-generation', owner_pin=self.owner,
                          generation=prefix.name, source_sha256=digest)
            source = payload, launcher, marker
            if new:
                _require(self.identity() == self.owner)
                _candidate(self.root, prefix, source)
            evidence.append(_generation(self.root, prefix, source))
        return evidence

    def verify(self):
        _require(self.generations() == self.evidence)
        for fd, files in self.records.items():
            _inventory(fd, files)
            for name, expected in files.items():
                _require(_file(fd, name) == expected)
        _inventory(self.root, (LOCK, self.control_name, *(p.name for p in self.prefixes)))
        _require(self.identity() == self.owner and self.directory_stamps() == self.stamps
                 and file_identity(os.fstat(self.root)) == self.root_stamp)

    def record(self, fd, name, value, issue):
        raw = _canonical(value)
        if issue:
            self.verify()
            record = _issue(fd, name, raw)
            self.stamps[fd] = file_identity(os.fstat(fd))
        else:
            record = _file(fd, name)
            _require(record[0] == raw)
        self.records[fd][name] = record
        return record[1]

    def operation(self, name, issue):
        if issue:
            operation = self.args.operation_id
        else:
            raw, pin = _file(self.control, name)
            record = boot.decode(raw)
            _require(type(record) is dict)
            operation = record.get('operation_id')
            self.records[self.control][name] = raw, pin
        _require(type(operation) is str and re.fullmatch('[0-9a-f]{32}', operation)
                 and operation not in self.operations)
        self.operations.add(operation)
        return operation

    def intent(self, name, value, issue):
        if issue:
            return self.record(self.control, name, value, True)
        raw, pin = self.records[self.control][name]
        _require(raw == _canonical(value))
        return pin

    def step(self, number, previous, issue):
        # The caller fixes the sequence, never scan for a plausible latest file.
        # Keep both selectors: publication is exclusive, never an overwrite.
        name = f'{number}.prepared.json'
        operation = self.operation(name, issue)
        selector = dict(schema=self.args.version, sequence=number, operation_id=operation,
                        source_pin=self.args.source_pin, target=self.evidence[number - 1])
        intent = dict(schema=self.args.version, phase='PREPARED', operation_id=operation, sequence=number,
                      prior=previous, selector=selector)
        prepared_pin = self.intent(name, intent, issue)
        selector_pin = self.record(self.control, f'{number}.selector.json', selector, issue)
        commit = dict(selector, phase='COMMITTED', prepared_pin=prepared_pin,
                      selector_pin=selector_pin, prior_receipt_pin=previous['receipt_pin'])
        commit_pin = self.record(self.control, f'{number}.committed.json', commit, issue)
        receipt_pin = self.record(self.anchor, f'{number}.json', dict(commit, commit_pin=commit_pin), issue)
        return dict(selector, selector_pin=selector_pin, commit_pin=commit_pin, receipt_pin=receipt_pin)

    def current_pin(self, receipt_pin):
        # Even deletion of a journal tail changes the caller's directory proof.
        return _digest([receipt_pin, self.stamps[self.control], self.stamps[self.anchor]])

    def claim(self, selected, issue):
        _require(self.args.version == 3)
        number = selected['sequence']
        name = f'{number}.claim.json'
        operation = self.operation(name, issue)
        raw, selected_pin = self.records[self.anchor][f'{number}.json']
        _require(selected_pin == selected['receipt_pin'])
        claim = dict(schema=3, phase='CLAIMED', sequence=number, operation_id=operation,
                     source_pin=self.args.source_pin, target=selected['target'],
                     selection_id=selected['operation_id'], selected_receipt_pin=selected_pin,
                     selected_sha256=state_sha256(raw))
        claim_pin = self.intent(name, claim, issue)
        anchored = dict(claim, claim_pin=claim_pin)
        receipt = self.record(self.anchor, name, anchored, issue)
        return dict(anchored, phase='QUALIFIED', claim_receipt_pin=receipt)

    def qualification(self, selected, issue):
        terminal = self.claim(selected, issue)
        if issue:
            # Re-read both durable claims, the selected receipt and the trees
            # before handing the same exclusive description to the verifier.
            self.verify()
            receipt = terminal['claim_receipt_pin']
            _qualify(self.lock, self.args, self.current_pin(receipt), terminal)
        # record() revalidates again before either exclusive publication.
        name = f"{selected['sequence']}.terminal.json"
        terminal_pin = self.record(self.control, name, terminal, issue)
        anchored = dict(terminal, terminal_pin=terminal_pin)
        receipt = self.record(self.anchor, name, anchored, issue)
        return dict(anchored, receipt_pin=receipt)

    def run(self):
        args = self.args
        new = args.action == 'owner-prepare'
        selecting = args.action == 'owner-select'
        manifest = dict(schema=args.version, sequence=0, owner_pin=self.owner, root=self.root_stamp,
                        source_pin=args.source_pin, candidates=self.evidence)
        initial = self.record(self.anchor, '0.json', manifest, new)
        state = dict(sequence=0, receipt_pin=initial, target=None, selector_pin=None)
        history = []
        if not new:
            number = int(args.sequence)
            prior_count = number - 1 if selecting else number
            for index in range(1, prior_count + 1):
                state = self.step(index, state, False)
                # A v3 successor always requires the previous qualification.
                # Inspect can prove either selection or settlement with its
                # exact acknowledged pin. Never choose a state by scanning.
                if args.version == 3 and (index < number or (
                        args.action == 'owner-inspect' and state['receipt_pin'] != args.receipt_pin)):
                    state = self.qualification(state, False)
                history.append(state)
            if args.action == 'verify-claim':
                response = self.claim(state, False)
                _require(response['claim_receipt_pin'] == args.receipt_pin
                         and response['operation_id'] == args.operation_id
                         and response['target']['generation'] == args.generation)
                self.verify()
                return response
            _require(state['receipt_pin'] == args.receipt_pin)
            if selecting:
                _require(args.generation == self.prefixes[number - 1].name)
                state = self.step(number, state, True)
                history.append(state)
            elif args.action == 'owner-qualify':
                _require(state['target']['generation'] == args.generation)
                state = self.qualification(state, True)
                history[-1] = state
            _require(state['operation_id'] == args.operation_id
                     and any(item['target']['generation'] == args.generation for item in history))
        self.verify()
        status = 'prepared'
        if not new:
            status = 'selected' if state['target']['generation'] == args.generation else 'retired'
            if status == 'selected' and state.get('phase') == 'QUALIFIED':
                status = 'qualified'
        return dict(status=status, execution_ready=False, sequence=state['sequence'],
                    receipt_pin=state['receipt_pin'], current_pin=self.current_pin(state['receipt_pin']),
                    candidates=self.evidence, history=history)


# Linux only. Re-exec the running trusted interpreter with no inherited
# environment or site hooks. No managed path is an import or program path.
_VERIFIER = """
import os, resource, signal, sys
resource.setrlimit(resource.RLIMIT_AS, (256 << 20, 256 << 20))
resource.setrlimit(resource.RLIMIT_CPU, (10, 10))
resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
signal.alarm(20)
sys.path.insert(0, os.getcwd())
import laf_managed
laf_managed._verify_claim()
"""


def _verify_claim():
    """Private, read-only child. Reconstruct the response from disk."""
    raw = sys.stdin.buffer.read(4097)
    _require(len(raw) <= 4096)
    data = boot.decode(raw)
    _require(type(data) is dict and raw == _canonical(data) and set(data) == {
        'lock', 'first', 'second', 'anchor', 'first_pin', 'second_pin', 'source_pin',
        'receipt_pin', 'current_pin', 'sequence', 'operation_id', 'generation'})
    lock = data.pop('lock')
    _require(type(lock) is int and lock > 2 and data['sequence'] in ('1', '2'))
    for key in ('first', 'second', 'anchor'):
        data[key] = Path(data[key])
    args = argparse.Namespace(action='verify-claim', version=3, **data)
    with ExitStack() as stack:
        response = _Journal(stack, args, retained_lock=lock).run()
    output = _canonical(response)
    _require(len(output) <= 4096 and os.write(1, output) == len(output))


def _qualify(lock, args, current_pin, expected):
    request = _canonical(dict(lock=lock, first=str(args.first), second=str(args.second),
                              anchor=str(args.anchor), source_pin=args.source_pin,
                              first_pin=args.first_pin, second_pin=args.second_pin,
                              sequence=args.sequence, operation_id=args.operation_id,
                              generation=args.generation, current_pin=current_pin,
                              receipt_pin=expected['claim_receipt_pin']))
    response = _canonical(expected)
    _require(lock > 2 and max(len(request), len(response)) <= 4096)
    deadline = time.monotonic() + 20
    child = subprocess.Popen(['/proc/self/exe', '-I', '-S', '-B', '-c', _VERIFIER],
                             cwd=boot.RUNTIME / 'integration', env={}, close_fds=True,
                             pass_fds=(lock,), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, bufsize=0)
    try:
        with child.stdout, child.stdin:
            # One Linux PIPE_BUF frame each way. Never accumulate output or
            # wait indefinitely for EOF, even on an unexpected extra writer.
            os.set_blocking(child.stdin.fileno(), False)
            _require(child.stdin.write(request) == len(request))
            child.stdin.close()
            # Popen.wait can synthesize exit 0 on ECHILD. Collect the real
            # status and reap in one syscall. Only this owner waits on pid.
            while time.monotonic() < deadline:
                pid, status = os.waitpid(child.pid, os.WNOHANG)
                if pid == child.pid:
                    child.returncode = os.waitstatus_to_exitcode(status)
                    break
                time.sleep(0.01)
            else:
                raise TimeoutError
            _require(child.returncode == 0)
            os.set_blocking(child.stdout.fileno(), False)
            _require(child.stdout.read(4097) == response and child.stdout.read(1) == b'')
        _require(child.stdin.closed and child.stdout.closed)
    finally:
        if child.returncode is None:
            try:
                child.kill()
            finally:
                child.wait(timeout=5)


def _owner_command(argv):
    parser = boot.Parser(description=__doc__, allow_abbrev=False)
    actions = ('owner-prepare', 'owner-select', 'owner-inspect')
    parser.add_argument('action', choices=('owner-source', *actions, 'owner-qualify-v3',
                                           *(name + '-v3' for name in actions)))
    if argv[0] != 'owner-source':
        for name in ('first', 'second', 'anchor'):
            parser.add_argument('--' + name, type=Path, required=True)
        parser.add_argument('--source-pin', required=True)
        if argv[0] not in ('owner-prepare', 'owner-prepare-v3'):
            for name in ('first-pin', 'second-pin', 'receipt-pin', 'current-pin', 'operation-id', 'generation'):
                parser.add_argument('--' + name, required=True)
            parser.add_argument('--sequence', choices=('1', '2'), required=True)
    options = [item.partition('=')[0] for item in argv if item.startswith('--')]
    _require(len(set(options)) == len(options) and sys.version_info >= (3, 12))
    args = parser.parse_args(argv)
    if args.action == 'owner-source':
        return dict(status='source', execution_ready=False, source_pin=_owner_source()[2])
    args.version = 3 if args.action.endswith('-v3') else 2
    args.action = args.action.removesuffix('-v3')
    for name, value in vars(args).items():
        if name.endswith('_pin'):
            _require(re.fullmatch('[0-9a-f]{64}', value))
    with ExitStack() as stack:
        return _Journal(stack, args).run()


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0].startswith('owner-'):
        try:
            result = _owner_command(argv)
        except (OSError, ValueError, RuntimeError, SyntaxError, OverflowError, subprocess.SubprocessError):
            print(json.dumps(dict(status='ambiguous', execution_ready=False)))
            return 1
        print(json.dumps(result))
        return 0
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('action', choices=('prepare', 'preflight'))
    parser.add_argument('--prefix', type=Path, required=True)
    parser.add_argument('--owner-pin')
    parser.add_argument('--receipt-pin')
    args = parser.parse_args(argv)
    try:
        if args.action == 'prepare' and args.receipt_pin is None:
            print(json.dumps(prepare(args.prefix, owner_pin=args.owner_pin)))
            return 0
        if args.action == 'preflight' and args.owner_pin is None and args.receipt_pin:
            print(json.dumps(preflight(args.prefix, receipt_pin=args.receipt_pin)))
            return 1
    except (OSError, ValueError, RuntimeError, SyntaxError):
        pass
    print(json.dumps(dict(status='blocked', execution_ready=False, code='MANAGED_INPUT_UNAVAILABLE')))
    return 1


if __name__ == '__main__':
    raise SystemExit(main())
