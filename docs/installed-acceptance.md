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

# Verify the installed LAF package against existing backends

Added 2026-11-15. This procedure exercises an existing owner-host installation.
It does not install dependencies, provision models, start/restart services or
replace a complete clean-host Quick Start.

Use the [new-prefix configuration](bootstrap.md) or the
[existing-owner configuration](integrated-plugin-install.md) first. Select the
existing SDK 1.30.0 and the real operator-owned Router. Optional Codex uses the
normal guarded daemon and the operator's existing authorized account. Run the
bootstrap admission check before attempting a new daemon. Retain ownership,
isolation, resource and uncertainty guards.

## Prepare one integrated profile for all three backends

Added 2026-12-11. For one catalog with 29 tool contracts, use the normal
integrated launcher, not `prepare --first-roundtrip` (which selects the
separate nine-tool profile and does not permit a Router binding). Set
`PREFIX` to a new owner-private prefix and gather the existing SDK
interpreter, already-operated Router socket and exact Router model ID,
approved native Codex binary and digest, one confirmed Codex model ID, and
one approved non-secret mailbox slot. These are the explicit inputs in the
[bootstrap](bootstrap.md) and [mailbox](backend-configuration.md#one-fixed-mailbox-slot-in-the-private-stdio-frontend)
procedures. Router and Codex model IDs come from different catalogs.

From the reviewed source package, run each command first with `--dry-run`,
then without it once the inputs are verified:

```sh
python3 -B runtime/integration/laf_bootstrap.py prepare \
  --prefix "$PREFIX" --sdk-python "$SDK_PYTHON" --single-ordinary-slot
BOOT="$PREFIX/runtime/integration/laf_bootstrap.py"
python3 -B "$BOOT" configure-router --prefix "$PREFIX" \
  --socket "$ROUTER_SOCKET" --model "$ROUTER_MODEL_ID"
python3 -B "$BOOT" configure-codex --prefix "$PREFIX" \
  --native "$NATIVE" --sha256 "$NATIVE_SHA256" \
  --workspace "$PREFIX/workspace" --model "$CODEX_MODEL_ID"
python3 -B "$BOOT" configure-mailbox --prefix "$PREFIX" \
  --task-id "$TASK_ID" --request-id "$REQUEST_ID" --request-sha256 "$REQUEST_SHA256"
```

If the native Codex package requires its Code Mode companion, add both
[companion flags](bootstrap.md#optional-existing-codex) to the Codex command.
Finish configuring all three before the first daemon, frontend or receipt use.
The standard launcher reads the same immutable `$PREFIX/plugin.json`
throughout. The ordinary scheduler and the Codex pipeline each have
concurrency one here; the canary pipeline still permits four stored thread
records and sixteen task records. Mailbox grants, experiments and the
ordinary orchestrator remain unconfigured in this setup. A tool may appear in
the catalog without its backend being enabled.

Run `python3 -B "$BOOT" doctor --prefix "$PREFIX"` and
`python3 -B "$PREFIX/launcher.py" --config "$PREFIX/plugin.json" --check`.
Confirm the three bindings are `configured_not_probed` and the historical
profile label is `integrated-32`. Neither command probes or starts a model,
daemon, account, or Tunnel. Verify [guarded daemon admission](bootstrap.md#atomic-configuration-and-explicit-daemon-launch)
and use its documented owner launch separately before the Codex test.
The new prefix does not change existing application settings or connections.
Local stdio does not require Entra or LAF-issued OAuth; keep the native
Codex account and any private connection's own authorization unchanged.

Use the initialized launcher to check all 29 contracts, confirm Router
readiness and both raw model allowlists, and make the three explicit checks
below from the same prefix. Preserve request IDs and reconcile an incomplete
operation before considering another submission.

1. With the selected Router model, submit one approved bounded prompt and
   read the owned job result.
2. Using the selected Codex model and the advertised effort, store one task,
   explicitly queue it, and read its completed result.
3. From the sending client, register the fixed mailbox request; from the
   open receiving client, get it using `{"selector":"registered"}` and save
   the answer; then read that answer from the sending client. These are
   explicit calls, not an automatic wake or callback.

The local synthetic witness for these three bindings is included in
`test_first_roundtrip`; it checks real stdio, local Unix sockets and durable
reconciliation, not an actual account or the hosted connection. A managed
client must negotiate on a fresh legacy stdio session before tool requests,
or use the supported per-request transport metadata. A cached catalog does
not initialize a fresh legacy process. If a managed client sends a legacy
call before negotiation, stop and obtain a fresh compatible connection;
do not remove the negotiation or authorization gates.

## Existing stdio Tunnel acceptance

Modification notice (2026-11-15): an existing stdio Tunnel/control-plane route
uses its approved binding and API-key-file reference. Keep those references and
the existing authenticated client. Do not display/copy key contents, reuse the
Tunnel key as an OAuth token, register a new client or broaden permissions for
acceptance. OAuth/HTTPS receiver setup is a separate future transport gate.

The service owner must first review the exact candidate, unused prefix, normal
daemon admission, current unit generations and rollback. Preserve the old
runtime/history. The bootstrap prefix's supported MCP command is:

    /usr/bin/python3 -B "$PREFIX/launcher.py" --config "$PREFIX/plugin.json"

The older `ops/frontend_cutover.py` transaction expects a `stdio/` archive and
targets the old runtime with raw Router arguments. It does not deploy this root
plugin ZIP or its new-prefix daemon. Use an explicitly adapted, reviewed owner
procedure; preserve its archive, ownership and uncertainty guards. A stale or
foreign Tunnel invocation must refuse. Never rewrite ownership or use a bare
manager command as a fallback.

After an authorized owner switch, check the same Tunnel's readiness and fresh
control-plane poll without reading its key. Then refresh the same connected
client and fetch the actual catalog: version 0.1.0, all 29 exact contracts and no
tools error, including `codex_models_list`. For the fixed-mailbox binding, the
`chat_mailbox_get_request` schema includes the explicit registered selector
alternative; verify the fresh managed client imports and uses it. The local
SDK acceptance derives the exact expected catalog from the checked binding,
not from a tool result. A cached 29-tool catalog without that alternative
does not qualify the bound profile. A cached 32-tool inventory or
transport-ready response does not establish that the new candidate is served.
Private owner evidence must also bind the running source/prefix to its archive.

Through that same existing client, read Router readiness, ordinary status and
owned Codex metadata. Require no active/held/pending work, no recovery and
confirmed executor release before the separately coordinated inference window.
Use fresh advertised model/effort data. Submit each bounded Flash/Codex action
once with identifiers saved before dispatch, and reconcile the same action after
lost replies. Do not create a second job through the local runner to replace an
uncertain remote result. Keep acknowledgments, terminal history, physical stop
and resource release as distinct evidence. No model/provider restart follows
from an acceptance refusal.

The local installed-runner checks below remain separate from that external
client path. Future HTTP OAuth metadata/discovery, client authorization and
signed receiver delivery also require their own selected references and proof;
public discovery alone establishes none of them.

## Optional HTTPS resource: operation grants

The existing private stdio/Tunnel route does not use this policy. The OAuth
protected HTTP adapter validates each bearer token before checking the
operation, then applies the same owner, resource, backend and replay checks.
The default transport scope is `mcp:access`. On its own it permits session
negotiation, not discovery or work. Configure the issuer to grant only the
appropriate additional scopes:

| Grant | HTTP operations |
| --- | --- |
| `mcp:read` | Version/capability and tool-list discovery, ping, Router status and model listing. A listed tool is not authorization to call it. |
| `mcp:infer` | Submit, observe or cancel the selected owner's Router job. This does not select or install a model. |
| `mcp:codex` | ACL-checked pipeline capabilities, provider models, owned threads/tasks and necessary pipeline operations. It does not permit the global pipeline tick. |
| `mcp:events` | Existing authenticated MCP event methods, when enabled. It does not grant a Codex tool or change the callback policy. |

Operation scopes are independent. Do not map `mcp:access` to broader scopes
automatically: old transport-only tokens fail closed for tool calls. A valid
token missing the current grant receives HTTP 403 and a Bearer scope challenge.
A missing or invalid token receives HTTP 401. A session does not retain old
operation grants after the token changes. Legacy global scheduler, mailbox,
experiments, and unknown tools are not remote-authorized by this table. Their
local/stdin variants are unchanged; stdio is not proof of a remote user.

The issuer still controls client authorization and token issuance. The
resource server binds ownership to its verified issuer and subject; these
operation scopes alone do not prove a particular client registration, a
deployed issuer, immediate revocation, or consent to any consequential action.
Verify those properties separately with the actual authorized reference
setup; no IdP registration or publication is implied by these source checks.

## Isolated installed runner

<!-- Modified 2026-12-31: clarify native home isolation and owner selection for the Codex canary. -->

Build a new source-only archive and use a new private `HOME` and plugin cache.
Before the first native [Codex marketplace command](codex-install.md#codex-local-marketplace-option),
an explicitly configured `CODEX_HOME` must already exist as an empty directory
owned by the operator with mode `0700`. Do not reuse an existing user's home,
Codex home or plugin cache.

Activate the new private `$HOME/.config/laf/plugin.json`. Preserve global
configuration and existing runtime state. Record the installed cache path,
archive hash and native version. Check the actual loader's `plugin/installed`
and `mcpServerStatus/list` results. Installation or 29 schemas alone is not
backend acceptance.

The runner below uses the installed .mcp.json command through an actual MCP
SDK client. It checks all archive/cache bytes, copied runtime source, version
0.1.0 and all 29 input schemas/annotations before calling a tool. This SDK
client test is separate from the Codex loader check; it is not a model-driven
outer Codex turn. Keep both pieces of evidence.

The paths are explicit operator selections, not portable defaults:

    SDK_PYTHON="/absolute/existing/sdk/bin/python"
    ACCEPT_HOME="/absolute/new/acceptance-home"
    INSTALLED="/absolute/isolated/plugin-cache/laf"
    ARCHIVE="/absolute/new/laf-0.1.0-source.zip"
    EVIDENCE="/absolute/private/acceptance-evidence"
    RUNNER="/absolute/reviewed/source/scripts/laf_acceptance.py"

    "$SDK_PYTHON" -B "$RUNNER" inspect --archive "$ARCHIVE" \
      --installed-root "$INSTALLED" --home "$ACCEPT_HOME" \
      --journal "$EVIDENCE/inspect.jsonl"

The evidence directory must already be owner-only 0700. Journals are private
0600 append-only files with an exclusive process lock. Redirect stdout/stderr
to new private files and retain exit statuses. These can contain model outputs
and local locators. Do not commit or publish them.

The `inspect` canary reads `laf_router_status` and `codex_capabilities`.
It selects neither a model nor an effort. A zero exit confirms that
observations were recorded. Backend execution remains unverified.

Before inference, coordinate with the service owner and verify readiness, an
idle queue, no active job, ownership and a quiet resource window. The runner
checks Router readiness and the allowlist again. It never recovers a latch,
restarts a service or repairs a refusal. Router submission may start/switch
providers: select only the exact model authorized for this window.

    "$SDK_PYTHON" -B "$RUNNER" local --model exact-approved-router-id \
      --archive "$ARCHIVE" --installed-root "$INSTALLED" --home "$ACCEPT_HOME" \
      --journal "$EVIDENCE/local.jsonl"

For the Codex canary, the owner must query `codex_models_list` on the active
LAF connection and follow `next_cursor` when present. Choose one current row
with `selectable: true`. Set `CODEX_MODEL_ID` to its exact `model` value and
`CODEX_EFFORT` to one exact member of that same row's
`supported_reasoning_efforts`.

    "$SDK_PYTHON" -B "$RUNNER" codex --workspace exact-approved-workspace \
      --model "$CODEX_MODEL_ID" --effort "$CODEX_EFFORT" \
      --archive "$ARCHIVE" --installed-root "$INSTALLED" --home "$ACCEPT_HOME" \
      --journal "$EVIDENCE/codex.jsonl"

Before starting a new thread, the runner reads the paginated catalog again.
It stops before `codex_thread_start` if it cannot finish pagination within
its bound, the model is no longer selectable or the row lacks that effort.

The local canary requests 16 output tokens, a 30-second Router deadline and a
45-second client wait. Codex requests one harmless response with a 160-second
client wait; its configured daemon deadline remains authoritative. Complete
startup plus one action is bounded by 200 seconds. The runner verifies the
stored selection and acknowledged context/turn forwarding separately.
Provider internal effort, billing and quota are not verified.

Each journal pins one candidate/configuration and reserves random identifiers
before dispatch. Reuse the same journal and command to reconcile interrupted
work. A lost Router admission response is followed only by GET of the original
handle. A lost Codex task response is reconciled by the server's original
immutable request key and exact arguments, before fresh catalog discovery. If
the first request never committed, the same original operation can be admitted;
the server never dispatches a duplicate key twice. No new key is generated.
The runner never infers task ownership from matching content or a thread list.
Unknown receipts and conflicting arguments stop the run. Do not create another
journal to retry uncertain work.

Cancellation is a separate action using the same journal:

    "$SDK_PYTHON" -B "$RUNNER" cancel --archive "$ARCHIVE" \
      --installed-root "$INSTALLED" --home "$ACCEPT_HOME" \
      --journal "$EVIDENCE/local.jsonl"

The runner records acknowledgment and a subsequent observation. It leaves
physical_stop_confirmed false: acknowledgment is not physical stop or resource
release. MCP disconnection also does not cancel a job. Codex completion requires
the daemon's executor-release confirmation and a clear reconciliation state.
The owned thread, ledger, cache, prefix and journal are retained. Confirm
terminal state and physical release through normal operator procedures before
any cleanup; the runner performs no destructive cleanup.

When a Codex submission response has no known task ID, cancellation refuses
rather than submitting work just to obtain a target. Explicitly reconcile the
original operation first. An authoritative task ID returned in an error reply
is retained for observation/cancellation, while the error still prevents a
successful acceptance claim.

Offline CI uses synthetic peers and temporary files to test this logic. Those
tests do not prove installation, native loading, an account or a model. Keep
source/offline, actual loader, real-account and real-model results distinct.
The Router canary verifies only the configured local inference path.
Use the exact supported inventory during the fresh-install check.

Modification notice (2026-11-15): a correlated native thread/read rejection is
distinct from a lost or mismatched acknowledgment. A notification can advance
the owned task during that read; the failed-read observation now returns the
current ledger state while retaining reconciliation UNKNOWN and no automatic
retry. Completion/cancellation history and executor release remain separate
checks. Fixed diagnostic code names and message categories never include raw
server messages. They do not establish why a native read was rejected. Offline
regressions cover the observed rejection phase and notification race; they do
not claim to reproduce or repair the original native cause.
