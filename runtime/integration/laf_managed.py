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
"""Prepare a new denied generation or inspect it from its trusted source package."""
import argparse
from contextlib import contextmanager, ExitStack
import json
import os
from pathlib import Path
import re
import stat
import sys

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


def _source(prefix, owner):
    # No independent public service or standalone public Router in a denied copy.
    payload = {name: data for name, data in boot.source_snapshot().items()
               if name.startswith(('integration/', 'private_codex/'))}
    launcher = boot.read_source(boot.PACKAGE / 'launcher.py')
    hashes = {name: state_sha256(data) for name, data in payload.items()}
    hashes['launcher.py'] = state_sha256(launcher)
    marker = dict(schema=3, profile='managed-generation', owner_pin=owner,
                  generation=prefix.name, source_sha256=_digest(hashes))
    return payload, launcher, marker


def _generation(directory, prefix, source):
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


def main(argv=None):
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
