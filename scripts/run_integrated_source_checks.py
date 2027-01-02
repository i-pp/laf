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

"""Strict supplemental source checks with independent result/inventory refusal guards."""
import json,sys,unittest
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


def require_ci_commands(workflow):
    # Both jobs check this before loading tests. Two managed invocations would
    # otherwise omit the source partition and the gate oracles themselves.
    command = '        run: python3 -B scripts/run_integrated_source_checks.py --ci-partition '
    runs = [line for line in workflow.splitlines() if 'run_integrated_source_checks.py' in line]
    if runs != [command + 'source', command + 'managed']:
        raise ValueError('Expected exactly one source and one managed CI invocation')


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
