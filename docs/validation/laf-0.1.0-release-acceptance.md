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

# LAF 0.1.0 release acceptance for issue #61

Added 2026-12-13. Development handoff for `laf-0.1.0-dev` at
`fa80c5a55ef7c9ac4ed1f0fcb0a43c5dd1734ade`. Live actions below require separate
owner authorization. Entra and OAuth are deferred.

## Evidence on hand

- The issue handoff records separate live witnesses for ChatGPT sending work
  to Codex and Codex sending a mailbox question to ChatGPT. These apply to
  the [nine-tool first-roundtrip profile](../first-roundtrip.md). The original
  live records were unavailable in this checkout.
- On the exact development baseline, 11 focused offline tests passed with
  Python 3.14.4, a private scratch HOME and temporary files. Three verify
  source version and workspace ZIP contracts, including one synthetic App
  dependency and preservation of an existing ZIP. Two verify synthetic
  archive-to-install byte equality and the exact 29-tool catalog comparator.
  Six verify journal retention, candidate pinning and reconciliation by the
  original key. [Package tests](../../scripts/test_codex_package.py) and
  [acceptance fixtures](../../scripts/test_installed_acceptance.py).
- The [local three-backend fixture](../../scripts/test_first_roundtrip.py)
  uses stdio and synthetic peers. It was outside this run. The isolated
  packaging suite subsequently passed all 35 cases on the same baseline
  (`--suite packaging --timeout-seconds 75` in
  [the isolation runner](../../scripts/source_test_isolation.py)). This ran
  pure configuration and synthetic ZIP checks with no service, socket,
  SDK execution, model or publication operations.

## Live acceptance gates

1. **Identify and discover one candidate.** Record the source commit, reviewed
   host archive SHA-256, owner prefix and binding digest, and the existing
   App and connection references in private evidence. If using the workspace
   ZIP, record its SHA-256 and package version (`0.0.1` at this baseline)
   alongside the server version (`0.1.0`). Use an isolated reference install
   with independent configuration, sockets and state. Verify the retirement
   of legacy registrations, aliases and execution paths as required by #60. In
   fresh authorized ChatGPT and Codex sessions, confirm one LAF entry per
   client over the same connection, successful protocol negotiation, and the
   same 29 exact tool contracts with no
   tool-list error, and a successful read-only `laf_router_status`. Compare
   names, descriptions, input schemas and annotations to the checked binding.
   Verify `codex_models_list` and the `{"selector":"registered"}` alternative
   in the mailbox schema. Pause if freshness, candidate identity or the
   imported schema is uncertain. [Managed connection procedure](../installed-acceptance.md#existing-stdio-tunnel-acceptance).
2. **Exercise the same candidate.** After owner admission and a clear execution
   state, verify one bounded Router job from ordinary ChatGPT and one from
   Codex, each completed and read back by the originating client. Record the
   explicit model selection and observed local model/provider for each receipt;
   a catalog response or cloud fallback does not pass. Verify one explicitly
   queued ChatGPT-to-Codex task through terminal result and executor release,
   and one Codex-to-ChatGPT mailbox exchange through the registered selector and back
   to Codex. Keep the same candidate and binding throughout. Record ownership,
   original request keys and handles, terminal results and release evidence.
   Reconcile an uncertain call with its original identifiers before dispatching
   further work. [Integrated profile procedure](../installed-acceptance.md#prepare-one-integrated-profile-for-all-three-backends).
3. **Prove a state-preserving update.** Before the approved update, record the
   current candidate and a read-only sample of owned receipts, journal keys,
   mailbox records and Codex task/history IDs. Confirm idle/reconciled state
   and preserve the prior prefix and evidence. Use the supported owner update
   path for the reviewed change and the verified refresh path on the same App.
   Record the expected catalog change. In fresh sessions in both clients,
   verify updated contracts, one entry, the same identity and access, and
   unchanged settings and installed models without another weights download.
   Read back the sampled records using their original IDs. Stop on missing
   state, changed access or unknown dispatch. A bootstrap runtime change
   requires a new unused prefix and reviewed generation adoption. Establish
   retained-state access before accepting the switch.
   [Owner update procedure](../integrated-plugin-install.md#existing-owner-host-update-flow)
   and [bootstrap binding lifecycle](../bootstrap.md#atomic-configuration-and-explicit-daemon-launch).

4. **Verify behavior and capture release evidence.** Record resource bounds and
   ownership checks, cancellation, restart retention, explicit UNKNOWN without
   replay, and rollback with data intact. Do not treat isolated fixture behavior
   as acceptance of the installed candidate. Link the accepted #60, #43 and #44
   evidence alongside the exact source revision, package digest, required CI
   and reviews. Keep protected main, tagging and publication separate.

The managed 29-tool candidate and state-preserving update remain open. The
smallest next step is to confirm the supported in-place metadata refresh for
the existing Cloud App with the owner or support. OpenAI documents a
[Refresh flow for directly connected custom MCP servers](https://developers.openai.com/plugins/deploy/connect-chatgpt#refresh-metadata);
the documented workspace control also depends on permission and a working
connection. Do not infer that the Refresh control for a direct connection is
available on a private plugin, or publish a plugin to get this control.
Once the applicable path is verified and authorized, start with a fresh
session and read-only catalog and Router status checks before any writes
or runtime update.

## Focused offline selection

Run these existing `unittest` methods from a private scratch HOME with
`TMPDIR` pointing to the same scratch directory and `scripts/` on the import
path. The run used `/usr/bin/python3 -I -B -S` with only `HOME`, `TMPDIR` and
`PATH` in the environment, and inserted the repository's `scripts/` directory
into `sys.path`. Exit 0, 11 run, zero failures, errors, or skips.

```text
test_codex_package.CodexPackage.test_release_identity_and_both_protocol_versions
test_codex_package.CodexPackage.test_workspace_zip_kinds_and_version_match_without_direct_mcp
test_codex_package.CodexPackage.test_workspace_builder_rejects_ambiguous_and_untrusted_binding
test_installed_acceptance.Fixtures.test_exact_installed_package_and_manifest
test_installed_acceptance.Fixtures.test_exact_catalog_gate_rejects_count_duplicate_schema_version_and_cursor
test_installed_acceptance.Fixtures.test_journal_partial_tail_fences_without_modification
test_installed_acceptance.Fixtures.test_journal_replacement_preserves_replacement
test_installed_acceptance.Fixtures.test_configuration_or_candidate_change_fences_resume
test_installed_acceptance.Fixtures.test_fsync_failure_prevents_dispatch_and_keeps_uncertain_intent
test_installed_acceptance.Fixtures.test_unknown_receipt_never_replays_generation
test_installed_acceptance.Fixtures.test_interruption_preserves_original_keys_on_reopen
```
