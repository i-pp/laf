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

# Added 2026-11-12: original portable integrated package preparation.
# Modified 2026-11-20: require Flash preload cleanup regressions in the exact source inventory.
# Modified 2026-11-20: require canonical KFD and bounded GPU observer regressions.
# Modified 2026-11-20: require Flash retry cancellation and watchdog regressions.
# Modified 2026-11-21: require model onboarding and workspace packaging regressions.
# Modified 2026-11-21: include the Python support floor regression.
# Modified 2026-11-24: account for three admission contention regressions.
# Modified 2026-12-05: exercise the new profile through its isolated launcher.
# Modified 2026-12-11: require the three-binding integrated launcher witness.
# Modified 2026-12-24: include isolated cold native device recovery.
# Modified 2026-12-24: require 13 additional pool evidence regressions.
# Modified 2026-12-24: include 19 notification and split-answer regressions and 4 legacy ledger cases.
# Modified 2026-12-25: include the Router prerequisite refusal regression.
# Modified 2026-12-25: require the 21 synthetic shared-engine contract cases.
# Modified 2027-01-02: require nine managed stdio and lease regressions.
# Modified 2027-01-02: require fifteen disposable claim and restart regressions.
# Modified 2027-01-02: require twelve product owner transaction regressions.
# Modified 2027-01-02: require two more owner interruption regressions.
# Modified 2027-01-02: require seven v3 metadata qualification regressions.
# Modified 2027-01-02: require five more v3 process and limit regressions.
# Modified 2027-01-02: isolate two fixed CI partitions and check their inventory.
# Modified 2027-01-02: check required CI steps and failure propagation from either partition.

"""Strict supplemental source checks with independent result/inventory refusal guards."""
import json,sys,unittest
import re
from pathlib import Path

def flatten(suite):
 for test in suite:
  if isinstance(test,unittest.TestSuite):yield from flatten(test)
  else:yield test

def run_checked(suite,expected,runner):
 ids=[test.id() for test in flatten(suite)]
 if type(expected) is not int or expected<=0 or len(ids)!=expected or suite.countTestCases()!=expected or len(set(ids))!=expected:raise ValueError('Empty, incomplete or duplicate selection; no execution')
 result=runner.run(suite)
 counts={key:len(getattr(result,key)) for key in ('failures','errors','skipped','expectedFailures','unexpectedSuccesses')}
 if result.testsRun!=expected or any(counts.values()) or not result.wasSuccessful():raise ValueError('Incomplete or non-green execution')
 return {'planned':expected,'run':result.testsRun,**counts}

# Cardinality is a machine refusal guard, not a coverage or product specification.
# Keep the loader's original group order. Importing a later fixture early can
# change sys.path or the modules visible to earlier tests.
GROUPS = (
    ('gate_oracles', ('test_strict_source_gate',), 14),
    ('source_cases', (
        'test_async_job_ack_disconnect', 'test_integrated_source', 'test_codex_package',
        'test_common_policy_language', 'test_english_source', 'test_ordinary_session_pool',
        'test_session_pool_boundary', 'test_resource_admission', 'test_resource_only',
        'test_resource_pipeline', 'test_resource_review', 'test_local_resource_admission',
        'test_resource_completion', 'test_flash_resource_admission', 'test_npu_resource_evidence',
        'test_resource_read_integration', 'test_scope_release_unknown',
    ), 347),
    ('codex_selection_cases', ('test_codex_selection_boundary', 'test_codex_catalog_effort'), 134),
    ('bootstrap_cases', ('test_bootstrap',), 40),
    ('binding_cases', ('test_bootstrap_bindings', 'test_native_recovery'), 81),
    ('managed_generation_cases', ('test_managed_generation',), 66),
    ('first_roundtrip_cases', ('test_first_roundtrip',), 5),
    ('test_isolation_cases', ('test_source_test_isolation',), 23),
    ('provider_history_cases', ('test_provider_history_feedback',), 37),
    ('provider_feedback_cases', ('test_provider_feedback',), 62),
    ('ordinary_feedback_cases', ('test_ordinary_provider_feedback',), 64),
    ('resource_selector_cases', ('test_bootstrap_resource_policy',), 28),
    ('production_policy_cases', ('test_bootstrap_production_policy',), 36),
    ('combined_setup_cases', ('test_combined_setup_resources',), 12),
    ('shared_engine_mock_cases', ('test_shared_engine_mock',), 21),
)


def groups_for(args):
    if not args:
        return GROUPS
    if args == ['--ci-partition', 'source']:
        return tuple(group for group in GROUPS if group[0] != 'managed_generation_cases')
    if args == ['--ci-partition', 'managed']:
        return tuple(group for group in GROUPS if group[0] == 'managed_generation_cases')
    raise ValueError('Expected no arguments or --ci-partition source|managed')


def _require(condition, context):
    if not condition:
        raise ValueError('Unexpected Minimum CI workflow: ' + context)


def _blocks(lines):
    """Group siblings by their common space indentation, retaining their children."""
    _require(isinstance(lines, list) and lines, 'expected an indented block')
    indent = len(lines[0]) - len(lines[0].lstrip(' '))
    blocks = []
    for line in lines:
        _require(line.startswith(' ' * indent), 'inconsistent indentation')
        line = line[indent:]
        if not line.startswith(' '):
            blocks.append([line])
        else:
            blocks[-1].append(line)
    return blocks


def _fields(lines):
    fields = {}
    for header, *body in _blocks(lines):
        match = re.fullmatch(r'([\w-]+):(?: +(.+))?', header, re.ASCII)
        _require(match is not None, 'expected a plain field')
        key, value = match.groups()
        _require(key not in fields, 'duplicate ' + key)
        if key == 'run' and value == '|':
            _require(body, 'empty script')
            prefix = ' ' * (len(body[0]) - len(body[0].lstrip(' ')))
            _require(all(line.startswith(prefix) for line in body), 'script indentation')
            value = tuple(line.strip() for line in body)
        elif key == 'needs':
            _require(not body and re.fullmatch(r'\[[-\w, ]+\]', value or ''), 'needs list')
            value = sorted(item.strip() for item in value[1:-1].split(','))
        elif value is None:
            _require(body, 'empty ' + key)
            value = body
        else:
            _require(not body, 'unexpected continuation of ' + key)
        fields[key] = value
    return fields


def _steps(lines):
    steps = []
    for header, *body in _blocks(lines):
        _require(header.startswith('- '), 'expected a step')
        step = _fields(['  ' + header[2:], *body])
        name = step.pop('name', '')
        _require(isinstance(name, str) and re.fullmatch(r'[\w ,.-]*', name), 'step name')
        for key in ('with', 'env'):
            if key in step:
                step[key] = _fields(step[key])
        steps.append(step)
    return steps


def _require_action(step, repository, inputs=None):
    action = step.pop('uses', None)
    _require(isinstance(action, str) and re.fullmatch(re.escape(repository) + '@[0-9a-f]{40}', action)
             and step == ({} if inputs is None else {'with': inputs}), repository)


# An independent expectation for each job. Comparing the two copies alone
# would accept the same weakened probe in both.
_ISOLATION = {'shell': 'bash', 'run': (
    'set -euo pipefail',
    'sudo apt-get update',
    'sudo apt-get install --yes --no-install-recommends bubblewrap',
    'bwrap --version',
    'help="$(bwrap --help)"',
    'for option in --ro-bind-fd --size --unshare-all; do',
    'if ! grep -Fq -- "$option" <<<"$help"; then',
    'echo "::error::Bubblewrap lacks required option $option"',
    'exit 1',
    'fi',
    'done',
)}


def require_ci_commands(workflow):
    """Catch accidental registration drift before either partition loads tests.

    Only the repository's space-indented block maps, compact "- " steps,
    plain fields, inline needs list and literal run scripts are supported.
    Blank lines and comments are insignificant in these particular commands.
    This is neither a YAML validator nor protection against edited CI code.
    """
    lines = [line for raw in workflow.splitlines()
             if (line := re.sub(r'(^| +)#.*', '', raw).rstrip())]
    _require(all('\t' not in line for line in lines), 'tab')
    root = _fields(lines)
    _require(root.keys() == {'name', 'on', 'permissions', 'jobs'}, 'workflow fields')
    jobs = _fields(root['jobs'])
    partitions = {'minimum': 'source', 'managed': 'managed'}
    _require(jobs.keys() == {*partitions, 'license', 'minimum_ci'}, 'job inventory')
    script = 'run_integrated_source_checks.py'
    _require(sum(line.count(script) for line in lines) == 2, 'strict invocation count')

    def checked_steps(key, name, runner, timeout):
        job = _fields(jobs[key])
        steps = _steps(job.pop('steps', None))
        expected = {'name': name, 'runs-on': runner, 'timeout-minutes': timeout}
        if key == 'minimum_ci':
            expected.update({'if': '${{ always() }}', 'needs': sorted([*partitions, 'license'])})
        else:
            _require_action(steps.pop(0), 'actions/checkout', {'persist-credentials': 'false'})
        _require(job == expected, key)
        return steps

    for key, partition in partitions.items():
        name = 'Minimum source checks' if key == 'minimum' else 'Managed source checks'
        steps = checked_steps(key, name, 'ubuntu-26.04', '15')
        strict = {'run': f'python3 -B scripts/{script} --ci-partition {partition}'}
        _require(all(isinstance(s.get('run'), (str, tuple)) and s.keys() <= {'run', 'shell', 'env'}
                     for s in steps), key + ' steps')
        _require(steps.count(_ISOLATION) == 1 and strict in steps
                 and steps.index(_ISOLATION) < steps.index(strict), key + ' isolation or strict step')
        _require(key != 'managed' or len(steps) == 2, 'managed steps')

    license_steps = checked_steps('license', 'License policy checks', 'ubuntu-24.04', '5')
    _require(len(license_steps) == 1, 'license steps')
    _require_action(license_steps[0], 'i-pp/license-check-ci')

    results = {'SOURCE_RESULT': 'minimum', 'MANAGED_RESULT': 'managed', 'LICENSE_RESULT': 'license'}
    aggregate = checked_steps('minimum_ci', 'Minimum CI', 'ubuntu-24.04', '2')
    _require(aggregate == [{
        'shell': 'bash',
        'env': {var: '${{ needs.' + job + '.result }}' for var, job in results.items()},
        'run': ('set -euo pipefail', *(f'test "${var}" = success' for var in results)),
    }], 'aggregate must require all three successes')


def main():
    root = Path(__file__).resolve().parents[1]
    sys.path[:0] = [str(root), str(root / 'scripts')]
    # When invoked as a script, tests must exercise this exact module instance.
    sys.modules.setdefault('run_integrated_source_checks', sys.modules[__name__])
    runner = unittest.TextTestRunner(verbosity=2)
    loader = unittest.defaultTestLoader
    args = sys.argv[1:]
    results = {}
    try:
        groups = groups_for(args)
        if args:
            require_ci_commands((root / '.github/workflows/minimum-ci.yml').read_text(encoding='utf-8'))
        del sys.argv[1:]  # Fixtures see the same command line as in a full run.
        if not groups or len({key for key, _, _ in groups}) != len(groups):
            raise ValueError('Empty or duplicate strict group selection')
        for key, modules, expected in groups:
            suite = (loader.loadTestsFromName(modules[0]) if len(modules) == 1
                     else loader.loadTestsFromNames(modules))
            results[key] = run_checked(suite, expected, runner)
    except ValueError as exc:
        print(json.dumps({'status': 'failed', 'reason': str(exc)}))
        return 1

    if args:
        print(json.dumps({'status': 'passed', 'ci_partition': args[1], **results}))
    else:
        # The historical JSON field order differs from the execution order.
        fields = ('gate_oracles', 'source_cases', 'codex_selection_cases', 'bootstrap_cases',
                  'binding_cases', 'managed_generation_cases', 'first_roundtrip_cases',
                  'provider_feedback_cases', 'ordinary_feedback_cases', 'provider_history_cases',
                  'test_isolation_cases', 'resource_selector_cases', 'production_policy_cases',
                  'combined_setup_cases', 'shared_engine_mock_cases')
        print(json.dumps({
            'status': 'passed',
            **{key: results[key] for key in fields},
            'bootstrap_scope': 'source/tempfiles/fake native and peer; bounded stdlib copied doctor/config CLI children; no SDK/native/socket/service/model',
            'scope': 'source checks and isolated stdio/Unix-socket fixtures; fake Codex peer, SDK metadata, owner HTTP handler and controller; no real backend or service',
        }))
    return 0


if __name__ == '__main__':
    from source_test_isolation import entrypoint
    raise SystemExit(entrypoint('integrated', main))
