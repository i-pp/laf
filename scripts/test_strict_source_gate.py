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
# Modified 2027-01-02: exercise the shared workflow preflight with registration mutations.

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

    def test_registered_jobs_and_aggregate(self):
        text = WORKFLOW.read_text(encoding='utf-8')
        require_ci_commands(text)

        # Reorder jobs and vary indentation, blank lines, comments and checkout pin.
        prefix, *jobs = re.split(r'(?m)(?=^ +(?:minimum|managed|license|minimum_ci):)', text)
        self.assertEqual(len(jobs), 4)
        formatted = prefix + '\n\n# another job\n'.join(reversed(jobs))
        formatted = re.sub(r'(?m)^ +', lambda m: '  ' + m.group(), formatted)
        formatted = re.sub(r'actions/checkout@[0-9a-f]{40}.*',
                           'actions/checkout@' + 'a' * 40 + ' # updated checkout', formatted)
        formatted = re.sub(r'needs: +\[.*\]', 'needs: [license, minimum, managed]', formatted)
        formatted = re.sub(r'(?m)^( +)- name:[^\n]*\n +uses: (i-pp/license-check-ci@[^\n]+)',
                           r'\1- uses: \2', formatted)
        require_ci_commands(formatted)

    def test_refuse_incomplete_workflow(self):
        # Keep comments and blank lines out of the mutation targets.
        lines = WORKFLOW.read_text(encoding='utf-8').splitlines()
        text = '\n'.join(line.split(' #')[0].rstrip() for line in lines
                         if line.strip() and not line.lstrip().startswith('#'))
        require_ci_commands(text)

        def reject(pattern, replacement, expected=1, *, job=None):
            with self.subTest(pattern=pattern, replacement=replacement, job=job):
                start, end = 0, len(text)
                if job is not None:
                    block = re.search(r'^( +)' + re.escape(job)
                                      + r':\n.*?(?=^\1[\w-]+:\n|\Z)',
                                      text, flags=re.M | re.S)
                    self.assertIsNotNone(block)
                    start, end = block.span()
                changed_block, count = re.subn(pattern, replacement, text[start:end], flags=re.M)
                changed = text[:start] + changed_block + text[end:]
                self.assertEqual(count, expected)
                self.assertNotEqual(changed, text)
                with self.assertRaises(ValueError):
                    require_ci_commands(changed)

        for partition, other in (('source', 'managed'), ('managed', 'source')):
            flag = '--ci-partition ' + partition
            for replacement in ('--ci-partition ' + other, '--ci-partition unknown',
                                '--ci-partition ', '', flag + ' || true', flag + '; exit 0'):
                reject(flag, replacement)

        # Swap the commands while keeping both present exactly once.
        swapped = re.sub(r'--ci-partition (source|managed)',
                         lambda m: '--ci-partition ' + ('managed' if m[1] == 'source' else 'source'),
                         text)
        with self.assertRaises(ValueError):
            require_ci_commands(swapped)

        for field in ('if: false', 'continue-on-error: true'):
            for target in ('name: +Minimum source checks', 'name: +Managed source checks',
                           'name: +License policy checks',
                           'run: +python3 .*--ci-partition source',
                           'run: +python3 .*--ci-partition managed',
                           r'env:(?=\n +[A-Z]+_RESULT:)'):
                reject(r'^( +)(' + target + r')', r'\1' + field + r'\n\1\2')
            # The license action may have a presentation name or use a compact step.
            reject(r'^( +)(- )?(uses: +i-pp/license-check-ci@.*)',
                   lambda m: m[1] + (m[2] or '') + field + '\n' + m[1]
                   + ('  ' if m[2] else '') + m[3], job='license')
            for job in ('minimum', 'managed'):
                reject(r'^( +)(run: +\|(?=\n +set -euo pipefail\n +sudo apt-get update))',
                       r'\1' + field + r'\n\1\2', job=job)
        # Independently test the aggregate condition and failure propagation,
        # rather than merely provoking a duplicate mapping key.
        reject(r'if: +\$\{\{ always\(\) \}\}', 'if: false', job='minimum_ci')
        reject(r'^( +)(name: +Minimum CI)', r'\1continue-on-error: true\n\1\2', job='minimum_ci')
        reject(r'^( +)(if: +\$\{\{ always\(\) \}\})', r'\1\2\n\1if: false', job='minimum_ci')

        source = r'^( +)  (run: .*--ci-partition source.*)'
        reject(source, r'\1  \2\n\1  \2')  # Duplicate mapping key.
        reject(source, r'\1  \2\n\1- \2')  # Duplicate step.
        reject(source, r'\1  \2\n\1    || true')  # Plain scalar continuation.
        # Also reject another invocation inside an otherwise unrelated source script.
        reject(source, r'\g<0>\n\1- run: |\n\1    python3 -B scripts/run_integrated_source_checks.py --ci-partition managed')
        reject(r'^ +- (?:name:[^\n]*\n +)?uses: +i-pp/license-check-ci@[^\n]*$', '', job='license')
        checker = r'uses: +i-pp/license-check-ci@[0-9a-f]{40}'
        for replacement in ('run: true', 'uses: other/license-check-ci@' + 'b' * 40,
                            'uses: i-pp/license-check-ci@main', 'uses: i-pp/license-check-ci@123abcd'):
            reject(checker, replacement)
        for job in ('minimum', 'managed', 'license'):
            reject('actions/checkout@', 'other/checkout@', job=job)
            reject('actions/checkout@[0-9a-f]{40}', 'actions/checkout@v7', job=job)
            reject('persist-credentials: +false', 'persist-credentials: true', job=job)
        for job in ('minimum', 'managed'):
            reject(r'set -euo pipefail(?=\n +sudo apt-get update)', 'set -uo pipefail', job=job)
            reject('sudo apt-get install .*bubblewrap', 'true', job=job)
            reject('--ro-bind-fd --size --unshare-all', '--size --unshare-all', job=job)
            reject(r'if ! grep -Fq .*; then(?=\n +echo "::error::Bubblewrap)', 'if false; then', job=job)
            reject(r'(echo "::error::Bubblewrap lacks required option \$option"\n +)exit 1',
                   r'\1exit 0', job=job)
        reject('set -euo pipefail', 'set -uo pipefail', job='minimum_ci')
        reject(r'needs: +\[.*\]', 'needs: [minimum, license]')
        reject(r'needs: +\[.*\]', 'needs: [minimum, managed, license, license]')
        reject(r'always\(\)', 'success()')
        reject(r'needs\.managed\.result', 'needs.minimum.result')
        for var in ('SOURCE_RESULT', 'MANAGED_RESULT', 'LICENSE_RESULT'):
            success = f'test "${var}" = success'
            reject(re.escape(success), 'true')
            reject(re.escape(success), success.replace('= success', '!= failure'))
            reject(re.escape(success), success + ' || true')
