<!--
KISS Open License Version 1.0 (KOL-v1)

SPDX-FileCopyrightText: 2026 I-plusplus Inc.
SPDX-License-Identifier: LicenseRef-KOL-v1

Copyright remains with its respective holders; original copyright and attribution notices must be preserved.
Contributors may add copyright notices for their own original modifications.
Distributed modifications must be identified as required by Section 4(c) of KOL-v1.

Use, modification, distribution, and incorporation into commercial or proprietary software are permitted
without license fees or source disclosure, subject to all terms of the complete KOL-v1 license.

Contributors grant the patent permissions stated in KOL-v1. Outputs are not covered merely because a
KOL-licensed tool produced them; embedded licensed material remains subject to applicable license terms.

THIS SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OR LIABILITY TO THE EXTENT PERMITTED BY APPLICABLE LAW.

This header is a summary, not a separate license or an amendment to KOL-v1.
All terms and conditions of KOL-v1 apply. See the accompanying LICENSE file for the complete license text.

Scope: This notice applies only to the project-authored metadata or documentation in this exact file. External material it describes retains its separate terms.
-->

<!-- Modified 2026-11-10: relocate the root README's software-test commands and result-accounting contract. -->
<!-- Modified 2027-01-02: document full strict accounting and the two required hosted partitions. -->

# Testing the source preview

[Back to Local AI Fabric](../README.md)

These checks exercise source behavior without provisioning a runtime. See
[source-preview and release gates](source-preview.md) for the separate hardware,
external-asset and distribution requirements.

## Portable and socket groups

For offline development, use an existing Linux Python 3.12 or later with standard
library support for `fcntl`, `resource` and Unix processes. No package installation,
Docker, model download, running Router or vendor SDK is needed for these commands.
From the repository root:

```sh
python3 -B scripts/check-laf.py --suite portable
python3 -B -m inference.local_platform.cli --help
python3 -B -m inference.local_platform.cli model --help
python3 -B -m inference.local_platform.cli model catalog
```

The portable runner executes unit/mocked checks, temporary-file operations and
owned fake subprocesses. It omits the explicitly enumerated private Unix-socket tests,
lists each unexecuted ID, and cannot report a full regression pass. Exit 0 means
the selected group passed with complete accounting and no skips; exit 1 means
test failure/error, and exit 2 means invalid execution or test inventory.

On an authorized executor where private Unix sockets and peer-UID queries work:

```sh
python3 -B scripts/check-laf.py --suite sockets
python3 -B scripts/check-laf.py --suite full
```

The socket group uses fake providers, not Docker or real models. The full group
combines both groups. A denied socket is an error, never an automatically skipped
or passing test. Native C++/ORT, real GPU/NPU, clean-host runtime and second-PC
checks are separate and are not run by this Python suite.

## Interpreting the result

The runner writes individual test results to stderr and a JSON summary to stdout.
Check `selected_suite_passed`, `full_python_regression_passed`, `tests_run`,
`failure_events`, `error_events`, `skipped` and the explicit `unexecuted` list.
A portable or socket-only pass never means the full Python suite passed.
See [the runner source](../scripts/check-laf.py) and
[the socket-test inventory](../scripts/laf_socket_test_ids.py).

A passing Python suite does not establish hardware support, a complete runtime
release, deployment readiness, security certification or redistribution rights.
Private historical counts and binary hashes are not acceptance of this tree.

Some component guides show focused `unittest` commands. Those select narrower
checks and do not replace the aggregate groups above. Do not omit failures or
unexecuted stages when recording results from another executor.

## Public evidence, not a fixed test-count specification

Use the [pull request checks](https://github.com/i-pp/laf/pull/12/checks) and the
[Minimum source CI history](https://github.com/i-pp/laf/actions/workflows/minimum-ci.yml)
to inspect commands, individual results, failure details and the tested commit.
A previous successful run does not accept a later source revision. For example,
[the recorded source run](https://github.com/i-pp/laf/actions/runs/43378069913)
belongs to commit `24b24b798b6354cd4eccdd9644ff5779f7181b2d`.

Test totals are run evidence, not a product specification or a number to maintain
in this guide. Machine checks may still reject empty, duplicate or incomplete
selections before execution. Those inventory guards prevent missing validation;
they do not measure behavioral coverage or replace the stated verification scope.
Dated historical records remain historical rather than requirements for new runs.


## Integrated Codex selection checks

```sh
python3 -B scripts/test_codex_selection_boundary.py
python3 -B scripts/test_codex_catalog_effort.py
python3 -B scripts/run_integrated_source_checks.py
```

These source/fake-peer checks cover provider catalogs, immutable caller intent,
offline explicit input storage, fresh omitted defaults, legacy fail-closed
behavior, raw effort transport, inspected version admission and OAuth owner
pagination inside the full HTTP response. The handler is called in memory; no
socket, real app-server, SDK child or model is started by the selection tests.
The strict runner also includes the existing source, ACK and ordinary-pool checks.
The standalone Core/Router Python suite above does not validate the vendored
Codex backend, and a forwarding-only test is not backend acceptance.

See repository-root `docs/codex-model-selection.md` for the behavioral contract.
The bundled `runtime/public_laf` copy of this guide documents the standalone
component; run the integrated commands from the repository/package root.


The integrated selection checks also submit through the OAuth Adapter into the
real temporary Pipeline, Events service and Outbox, and through the existing
DaemonPipelineProxy/daemon/HostGateway route with fake owned transport. They
verify owner access to definitively persisted pre-turn blockers, foreign denial,
immutable origin conflicts, uncertainty/forgery refusal and bounded read-only
ledger proof. A binding test that prearranges task ownership is not a substitute
for this composed submission path. No socket or model is used.


## Strict integrated checks in CI

Run `python3 -B scripts/run_integrated_source_checks.py` without arguments for
the full local check. It loads all 15 groups in order in one isolated process
with a single 600-second limit and reports the full JSON summary. A timeout
leaves the run incomplete.

The [Minimum source CI workflow](../.github/workflows/minimum-ci.yml) splits
that same inventory into two fixed commands. Each job has a 15-minute limit
and starts its own isolated strict run with the same 600-second limit.

| Job | Strict command | Inventory |
| --- | --- | --- |
| Minimum source checks | `python3 -B scripts/run_integrated_source_checks.py --ci-partition source` | All 14 groups except managed generation, in original order |
| Managed source checks | `python3 -B scripts/run_integrated_source_checks.py --ci-partition managed` | The entire `test_managed_generation` module |

At the split, the source partition retains all 899 prior cases and adds five
inventory and workflow checks to the nine gate oracles. Managed retains all 66
cases. Each group must load exactly its expected number of unique tests and
run them all with zero failures, errors, skips, expected failures or unexpected
successes. The isolation guard must also pass. Partition JSON identifies
`ci_partition` and reports only the groups that ran.

The always-run **Minimum CI** job requires success from both jobs and
**License policy checks**. A missing result, cancellation, skip or failure
cannot satisfy the gate. These offline checks leave product acceptance unchanged.

## Isolated source tests

Modified 2026-11-15. Supported source suite commands automatically enter the
existing Bubblewrap runner before loading fixtures. Linux private user, mount,
PID, network and IPC namespaces are mandatory. The real OS-account home and
host temporary/runtime directories are hidden by separately bounded private
tmpfs mounts. Source is read-only; the canonical default resource-ledger path is
an empty read-only scratch bind inside the private home. The launcher never
creates that destination in the real home, inspects a production ledger or
falls back to an unisolated process. No packages or host settings are changed.

The namespace has a fresh bounded root and exposes only needed system trees
read-only. The child checks actual mount/namespace/UID evidence, closes inherited nonstdio
descriptors, receives only null stdin and captured output pipes, and installs a process-wide SQLite/default-path audit guard before
test imports. This catches an omitted fixture directory even through alternate
Ledger classes. An unexpected guarded access makes the suite fail independently
of caught test exceptions. Physical mounts also protect descendants that do not
inherit the Python hook. Raw resource-fixture imports refuse outside this proven
boundary; an environment hint alone is insufficient.

Run a focused fixture through the same boundary:

```sh
python3 -B scripts/source_test_isolation.py --suite focused --module test_provider_feedback
```

Use `--suite integrated`, `--suite root -- --suite full`, `--suite bundle --
--suite full` or `--suite packaging` for complete source groups. A protected
independent review harness can be supplied with `--suite harness --harness-file
<FILE> --harness-sha256 <EXACT_SHA256>`; its source root inside the namespace is
`/source`. Harness files must be protected Python files in private `/tmp` or
the source scripts directory. `--timeout-seconds` accepts only a finite bound
within the runner's maximum. There is no arbitrary shell command option. Missing Bubblewrap or
denied namespaces refuse before tests; provide an authorized suitable test
environment instead of weakening isolation. This protects wrapped tests and
their descendants, not arbitrary same-UID host commands or live acceptance.
Production/default ledger incident evidence must be preserved; do not remove or
rewrite the existing ledger as a test setup or cleanup step.

Fresh exec children using supported entrypoints install their own process guards
and final verdict even with an inherited isolation receipt. Descriptor-relative
Python filesystem operations are checked against their actual directory FD;
removing a fixture symlink preserves the native no-follow semantics. A late
unraisable resource warning exits the isolated process unsuccessfully, including
during interpreter teardown after ordinary result reporting.
