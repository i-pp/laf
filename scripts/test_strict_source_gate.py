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
# Modified 2027-01-02: pin the strict inventory and required CI job wiring.

"""Strict result oracles and static checks of the integrated CI inventory."""
import re
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from run_integrated_source_checks import groups_for, require_ci_commands, run_checked


class StrictGate(unittest.TestCase):
 def suite(self):return unittest.TestSuite([unittest.FunctionTestCase(lambda:None)])
 def result(self):return SimpleNamespace(testsRun=1,failures=[],errors=[],skipped=[],expectedFailures=[],unexpectedSuccesses=[],wasSuccessful=lambda:True)
 def reject_result(self,key,value):
  result=self.result();setattr(result,key,value)
  with self.assertRaises(ValueError):run_checked(self.suite(),1,SimpleNamespace(run=lambda suite:result))
 def test_valid(self):self.assertEqual(run_checked(self.suite(),1,SimpleNamespace(run=lambda suite:self.result()))['run'],1)
 def test_empty_no_execution(self):
  runner=Mock()
  with self.assertRaises(ValueError):run_checked(unittest.TestSuite(),1,runner)
  runner.run.assert_not_called()
 def test_duplicate_no_execution(self):
  runner=Mock();test=next(iter(self.suite()))
  with self.assertRaises(ValueError):run_checked(unittest.TestSuite([test,test]),2,runner)
  runner.run.assert_not_called()
 def test_skip(self):self.reject_result('skipped',[('case','reason')])
 def test_xfail(self):self.reject_result('expectedFailures',[('case','reason')])
 def test_incomplete(self):self.reject_result('testsRun',0)
 def test_failure(self):self.reject_result('failures',[('case','reason')])
 def test_error(self):self.reject_result('errors',[('case','reason')])
 def test_unexpected_success(self):self.reject_result('unexpectedSuccesses',['case'])


# Independent snapshot of cfbfce3 in execution order, keyed by JSON field.
BASE = (
    ('gate_oracles', ('test_strict_source_gate',), 9),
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
WORKFLOW = Path(__file__).resolve().parents[1] / '.github/workflows/minimum-ci.yml'


class StrictInventory(unittest.TestCase):
    def test_full_inventory(self):
        key, modules, count = BASE[0]
        self.assertEqual(groups_for([]), ((key, modules, count + 5), *BASE[1:]))

    def test_exact_partition_cover(self):
        source = groups_for(['--ci-partition', 'source'])
        managed = groups_for(['--ci-partition', 'managed'])
        self.assertEqual(managed, (BASE[5],))
        self.assertEqual(source, groups_for([])[:5] + BASE[6:])
        self.assertEqual(sum(group[2] for group in source), 899 + 5)
        self.assertCountEqual(source + managed, groups_for([]))
        self.assertTrue({m for _, names, _ in source for m in names}.isdisjoint(managed[0][1]))

    def test_refuse_invalid_partition(self):
        for args in (['--ci-partition'], ['--ci-partition', ''], ['--ci-partition', 'unknown'],
                     ['--ci-partition', 'source', '--ci-partition', 'source'],
                     ['--ci-partition', 'managed', '--ci-partition', 'source'],
                     ['--ci-partition', 'source', 'managed'], ['test_managed_generation']):
            with self.subTest(args=args), self.assertRaises(ValueError):
                groups_for(args)

    def check_workflow(self, text):
        # Check the repository's literal job/step layout, without a YAML dependency.
        jobs = re.split(r'^  ([\w-]+):\n', text.partition('\njobs:\n')[2], flags=re.M)
        self.assertEqual(jobs[1::2], ['minimum', 'managed', 'license', 'minimum_ci'])
        source, managed, license_job, aggregate = jobs[2::2]
        self.assertTrue(license_job.startswith('    name: License policy checks\n'))
        steps = source.split('      - name: ')
        self.assertEqual(steps[0], """    name: Minimum source checks
    runs-on: ubuntu-26.04
    timeout-minutes: 15
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
        with:
          persist-credentials: false
""")
        prerequisite = [s for s in steps if s.startswith('Install hosted source-test isolation prerequisite\n')]
        self.assertEqual(len(prerequisite), 1)
        command = '        run: python3 -B scripts/run_integrated_source_checks.py --ci-partition '
        strict = 'Strict ACK and source-builder checks with negative gate oracles\n' + command + 'source\n'
        self.assertIn(strict, steps)
        self.assertLess(steps.index(prerequisite[0]), steps.index(strict))
        self.assertEqual(text.count('run_integrated_source_checks.py'), 2)
        self.assertEqual(managed, steps[0].replace('Minimum source', 'Managed source')
                         + '      - name: ' + prerequisite[0]
                         + '      - name: Strict managed generation checks\n' + command + 'managed\n\n')
        self.assertEqual(aggregate, """    name: Minimum CI
    needs: [minimum, managed, license]
    if: ${{ always() }}
    runs-on: ubuntu-24.04
    timeout-minutes: 2
    steps:
      - name: Require all minimum checks to succeed
        shell: bash
        env:
          SOURCE_RESULT: ${{ needs.minimum.result }}
          MANAGED_RESULT: ${{ needs.managed.result }}
          LICENSE_RESULT: ${{ needs.license.result }}
        run: |
          set -euo pipefail
          test "$SOURCE_RESULT" = success
          test "$MANAGED_RESULT" = success
          test "$LICENSE_RESULT" = success
""")

    def test_registered_jobs_and_aggregate(self):
        text = WORKFLOW.read_text(encoding='utf-8')
        require_ci_commands(text)
        self.check_workflow(text)

    def test_refuse_incomplete_workflow(self):
        text = WORKFLOW.read_text(encoding='utf-8')
        for value in ('managed', 'unknown', ''):
            with self.subTest(source=value), self.assertRaises(ValueError):
                require_ci_commands(text.replace('--ci-partition source', '--ci-partition ' + value))
        for original, replacement in (
            ('--ci-partition managed', '--ci-partition source'),
            ('--ci-partition source', '--ci-partition unknown'),
            ('--ci-partition managed', ''),
            ('    name: Managed source checks', '    if: false\n    name: Managed source checks'),
            ('[minimum, managed, license]', '[minimum, license]'),
            ('always()', 'success()'),
            ('needs.managed.result', 'needs.minimum.result'),
            ('test "$SOURCE_RESULT" = success', 'true'),
            ('test "$MANAGED_RESULT" = success', 'test "$MANAGED_RESULT" != failure'),
            ('test "$LICENSE_RESULT" = success', 'true'),
        ):
            with self.subTest(original=original, replacement=replacement):
                self.assertIn(original, text)
                with self.assertRaises(AssertionError):
                    self.check_workflow(text.replace(original, replacement))
