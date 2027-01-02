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

<!-- Modified 2026-12-31: separate December observations and outstanding release gates from the original handoff. -->
<!-- Modified 2027-01-02: record independently isolated model-management source and fixture results. -->
<!-- Modified 2027-01-02: distinguish historical and later qualification commits and CI scope. -->
<!-- Modified 2027-01-02: clarify the #60 transition gap and propose source and state ownership. -->

# LAF 0.1.0 release acceptance for issue #61

## Acceptance status on 2026-12-31

**Issue #61 remains open.** The December 26 and 30 checks used the same
LAF source candidate, `caafdf1fa24ce0bb7e1ddb146d362b2fb906986f`. They
verified different parts of the release procedure.

- **2026-12-31 - Metadata refresh (partial #60 evidence).** During an
  authorized idle check on the existing non-shared App, the Refresh
  control reported success. The December 26 runtime was unchanged. The
  29 unique visible tool names and the split of 17 Read and 12 Write
  matched the previous catalog. A fresh ordinary Chat composer selected
  the same App. The original conversation retained the synthetic result
  headings and App references. Read-only comparisons of logical records
  in the ledger and mailbox detected no changes. This metadata-only
  refresh did not test a changed package or migration using original IDs.
  The check did not observe complete tool contracts in fresh sessions
  on both clients or propagation of changed metadata.
- **2026-12-30 - Native discovery (#60).** In a clean, offline disposable
  VM, Codex 0.180.0 enabled LAF 0.1.0 from the local marketplace. The
  cache and copied runtime matched the 460-member source ZIP. MCP SDK
  1.30.0 and the native loader each discovered all 29 tools. The only
  description difference was the uniform native attribution suffix.
  Neither client called a tool. See the [archive digest, protocol checks
  and execution limits](../codex-install.md#native-discovery-on-2026-12-30).
- **2026-12-26 - Both directions on the same private App.** Two real
  exchanges reached terminal results on the existing App. ChatGPT read
  back the result of a task sent to Codex. Codex read back the answer
  to a mailbox request sent to ChatGPT. Earlier history was retained
  offline. It was not migrated into the online service.
- **2026-12-24 - CPU-only transport.** A separate historical run verified
  transport from both ChatGPT and Codex. It does not establish operation
  on the current candidate, a shared GPU+CPU profile or model quality.

Model registration is partial in the reference setup (#43); the later
source and fixture qualification is recorded below. Both clients still need
to complete and read back Router jobs on the same GPU+CPU profile (#44, #61). The
managed update that preserves state remains unverified (#60). Release
acceptance requires the integrated checks on one candidate and binding
(#61).

[Issue #80](https://github.com/i-pp/laf/issues/80) defers NPU integration
to 0.2.0. NPU remains optional for 0.1.0. Preserve existing disabled
settings such as `"npu_enabled": false`.

### Model-management source qualification (issue #43, 2027-01-02)

The existing model-management CLI keeps discoverable upstream repositories,
reviewed artifacts, recorded owner-local asset identities, current engine
inventory, and Router-advertised IDs separate. The reviewed artifact catalog
has one recorded candidate (SmolLM2 135M Q4_K_M, explicitly CPU smoke only);
it does not promote a new or changed tag from a current metadata response.
See the [model-management guide](../laf-model-management.md).

**Historical local qualification:** on development source
`07f5f71fed55aa6d7366807a1b4df68d7c3292a4`, the complete root and bundled
Python regression suites both passed all 638
tests with Python 3.14.4, no failure, error, skip or unexecuted test. The
tests ran with the repository-supported private filesystem/network isolation
and the guard reported zero unexpected operations. In each suite, 73
model-management, 14 model-setup and 41 local client model-catalog tests
passed. The root and bundled model-management/setup source blobs match.
[CI 53197391791](https://github.com/i-pp/laf/actions/runs/53197391791)
covered the reviewed predecessor's byte-identical development content
(`b7f5c5390403b3fc2676ceb2b1995721e8dbbaff`) with the root suite, not the
separate local bundle run. This does not assert new post-merge CI.

**Later local qualification:** candidate
`24c48863ab3c0847e363990548eda2ede48a52bd` adds one regression per edition: a
matching pinned manifest alongside a different current model-card revision
must preserve the historical reviewed card revision, runtime evidence and
review link. It does not imply that the newer card has been reviewed.
On that candidate, both local isolated suites passed 639/639, including
all 15 model-setup tests. The new test performs synthetic metadata reads
only. [CI 53218108244](https://github.com/i-pp/laf/actions/runs/53218108244)
independently passed the root suite (639/639) at the same candidate, not the
separate local bundle suite. These identities describe completed runs on
the cited commits, not a run retroactively attributed to this later
documentation correction.

| #43 contract | Source/fixture evidence |
| --- | --- |
| Independently reviewed downloadable artifact identity, not discovery | Reviewed manifest match, mutable tag drift, metadata unavailability and placeholder refusal tests. Existing review records source, engine, license, quantization, size and pinned manifest/model-layer identity. |
| Separate versioned local registry | Import existing engine identity and owner-controlled GGUF, preserve ownership, reject invalid/changed/missing paths and conflicting IDs, distinguish managed versus imported deletion authority. |
| Non-destructive migration | Verify legacy model identity, preserve original `models.json`, refuse changed/uncertain or conflicting inventory; atomic snapshot publication and interrupted/replaced pointer cases. |
| Installed, selectable and loaded are distinct | Registry reports `not_queried`; engine inspection uses only inventory/loaded GETs; current Router catalog separately determines selectability. Contradictory states and unavailable Router remain distinct rather than implying readiness. |

These checks qualify the source/fixture implementation. No public manifest
was refreshed, no weights downloaded, no actual user store registered or
migrated, and no inference or live Router was contacted. This is not a
claim about current upstream tag freshness, live model readiness, GPU/CPU
reference configuration (#44), runtime transition (#60) or integrated
release acceptance (#61). The issue's fixture requirements have evidence;
the separate reference acceptance remains unverified.

To reproduce the historical 638-test result, check out the first cited
source (07f5f71); for the later 639-test result, check out the second
(24c48863). From the respective checkout, use the documented isolated
runner:

    python3 -B scripts/source_test_isolation.py --suite root -- --suite full
    python3 -B scripts/source_test_isolation.py --suite bundle -- --suite full

## Historical handoff of 2026-12-13

Added 2026-12-13. Development handoff for `laf-0.1.0-dev` at
`fa80c5a55ef7c9ac4ed1f0fcb0a43c5dd1734ade`. Live actions below require separate
owner authorization. Entra and OAuth are deferred.

### Evidence on hand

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

### Live acceptance gates

1. **Identify and discover one candidate.** Record the source commit, reviewed
   host archive SHA-256, owner prefix and binding digest, and the existing
   App and connection references in private evidence. If using the workspace
   ZIP, record its SHA-256 and package version (`0.0.1` at this baseline)
   alongside the server version (`0.1.0`). Use an isolated reference install
   with independent configuration, sockets and state. Verify the retirement
   of legacy registrations, aliases and execution paths as required by #60. In
   fresh authorized ChatGPT and Codex sessions, confirm one LAF entry per
   client over the same connection, successful protocol negotiation, and the
   same 29 exact tool contracts with no tool-list error. Compare
   names, descriptions, input schemas and annotations to the checked binding.
   Verify `codex_models_list` and the `{"selector":"registered"}` alternative
   in the mailbox schema. Pause if freshness, candidate identity or the
   imported schema is uncertain. The [standalone five-tool Router adapter](../laf-mcp.md)
   and the [narrow nine-tool profile](../first-roundtrip.md) each have their
   own acceptance scope. The integrated gate requires the 29 exact contracts.
   [Managed connection procedure](../installed-acceptance.md#existing-stdio-tunnel-acceptance).
2. **Exercise the same candidate.** After discovery, the selector-only
   `chat_mailbox_get_request({"selector":"registered"})` read can be checked on
   the existing owner-approved, nonshared connection without a mailbox write or
   Codex dispatch. On the
   [integrated stdio adapter](../../runtime/integration/laf_stdio_cli.py),
   an explicitly unconfigured Router can still expose its tool contracts.
   Its status returns `BACKEND_UNCONFIGURED` with `dispatch_started: false`.

   For the selector read, verify that the actual response reached the
   originating ordinary ChatGPT event. Tie the active serving stdio child and
   its audit session to the reviewed artifact, prefix and binding. Match the
   returned `call_id` to the unique ordered begin/end audit pair, including
   selector, adapter-side RPC hash and result status. If ChatGPT does not
   expose the result's `call_id`, require an authorized request-and-response
   trace linking that ChatGPT event and delivery to the child's typed JSON-RPC
   ID, including any relay ID translation, and correlate the child reply to
   that audit pair. An adapter audit return alone leaves client delivery open.
   If attribution or delivery cannot be observed, leave this read unverified.
   A successful read covers only the selector step.
   [Selector and audit implementation](../../runtime/private_codex/src/legacy_tool_adapter.py).

   With the respective bindings and access verified, owner admission and a
   clear execution state, both exchanges can precede Router readiness. Verify
   one explicitly queued ChatGPT-to-Codex task through terminal result readback
   in ordinary ChatGPT and executor release. Verify one Codex-to-ChatGPT mailbox
   exchange through the registered selector, answer save in ChatGPT and answer
   readback in Codex.

   For integrated release acceptance, require a successful read-only
   `laf_router_status` and verify one bounded Router job from ordinary ChatGPT
   and one from Codex, each completed and read back by the originating client.
   Record the explicit model selection and observed local model/provider for
   each receipt. A catalog response or cloud fallback does not pass. Keep the
   same candidate and binding across all integrated checks. If Router setup
   requires a different binding or generation, verify the integrated gates on
   that candidate using the existing owner procedures. Record ownership,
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

**Issue #60 remains open.** The December 31 check established a supported
in-place metadata refresh for this App only. OpenAI documents a
[Refresh flow for directly connected custom MCP servers](https://developers.openai.com/plugins/deploy/connect-chatgpt#refresh-metadata).
The workspace control requires permission and a working connection. Do not
assume other private plugins have this control or publish a plugin to get it.

### Proposed source and state ownership for #60

**The state-preserving runtime transition is unimplemented.** The next
step is design review. Neither implementation nor activation is approved.
Managed v1-v3 remain deny-only. Existing schema1/2 behavior, direct-entry
refusals, normal operating rules and issue acceptance criteria are unchanged.
A new versioned contract would separate three roles.

- **Immutable source.** The old and new generations would use distinct,
  independently reviewed source versions. Qualifying or pinning a
  candidate would authorize neither execution nor a switch.
- **Stable owner state.** The owner would retain receipts, history,
  settings and installed models independently of either source version.
- **Controlled lifecycle.** A separate, explicitly authorized lifecycle
  would require confirmed settlement of admitted frontend and backend work
  and release of the resources owned by that lifecycle before a switch.
  Unknown completion would block a switch even after a process or lock
  disappears. No outcome would be inferred from an unacknowledged record,
  and no automatic replay would occur.

The proposed first scope would retain the existing backend and its owner
state, not replace services or adopt existing data implicitly. Source and
state compatibility, the authority contract and actual lifecycle would
need independent review before implementation. A metadata refresh alone
cannot satisfy gate 3.

Later acceptance must start with read-only catalog checks in fresh sessions
and a pre-update sample before any writes or runtime update. After a
separately approved change, verify all 29 exact tool contracts in fresh
ChatGPT and Codex sessions on the same App and connection, read back the
sample using the original IDs, and confirm that settings and installed
models are unchanged without another download.

Integrated acceptance on one candidate and binding (#61) remains open.
Router readiness still requires independent verification. ChatGPT and
Codex must each complete and read back a Router job on the same GPU+CPU
profile (#44).

### Focused offline selection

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
