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

This header is a summary, not a separate license or an amendment to KOL-v1. See the accompanying LICENSE file.
-->

<!-- Added 2026-12-05: document the first-roundtrip launcher profile and live acceptance boundary. -->

# Try one roundtrip in each direction on an existing owner host

This procedure uses an installed LAF 0.1.0 source package, its pinned MCP SDK
1.30.0 interpreter and an existing trusted native Codex installation. The
guarded Codex daemon uses its normal authorized account. To begin on a fresh
host, complete the [install-only check](codex-install.md#verify-a-fresh-online-install)
first. Before attempting a real ChatGPT roundtrip, satisfy the connection
requirements below. To verify the Router, Codex pipeline and mailbox with
one 29-tool catalog, use the [separate integrated profile](installed-acceptance.md#prepare-one-integrated-profile-for-all-three-backends).

## Prepare the one launcher config

Choose a new private `PREFIX` outside source and the plugin cache. Its
parent must already exist with [protected ancestry](bootstrap.md#run-from-the-downloaded-source).
Set `SDK_PYTHON` to the existing SDK interpreter. Set `NATIVE` and
`NATIVE_SHA256` to the previously verified native executable and its expected
digest. Set `CODEX_MODEL_ID` to the one approved raw Codex model ID. When the
native needs its Code Mode companion, include the
[two companion path and digest flags](bootstrap.md#optional-existing-codex).

For the question Codex will send, select an approved task UUID, request UUID
and the SHA-256 of the exact non-secret UTF-8 question bytes. Put those values
in `TASK_ID`, `REQUEST_ID` and `REQUEST_SHA256`. The mailbox IDs identify
that question and its reply. The Codex execution in the other direction gets
its task ID from `codex_chat_store`.

From the installed source package root, run the following once. Append
`--dry-run` to validate the selections before creating the prefix.

```sh
python3 -B runtime/integration/laf_bootstrap.py prepare --first-roundtrip \
  --prefix "$PREFIX" --sdk-python "$SDK_PYTHON" \
  --native "$NATIVE" --sha256 "$NATIVE_SHA256" --model "$CODEX_MODEL_ID" \
  --task-id "$TASK_ID" --request-id "$REQUEST_ID" --request-sha256 "$REQUEST_SHA256"
```

The resulting `$PREFIX/plugin.json` is the only launcher config to select.
Preparation records both approved bindings in the private runtime and
selects the existing single-worker and bounded Codex policies for the new prefix.
The prefix permits one Codex thread, one stored Codex task and one mailbox
request.

## Start the existing stdio frontend

Use this MCP command from the owner client:

```sh
python3 -B "$PREFIX/launcher.py" --config "$PREFIX/plugin.json"
```

Before using Codex tools, the operator must separately verify admission and
have the [existing guarded owner daemon](bootstrap.md#atomic-configuration-and-explicit-daemon-launch)
serving this exact prefix. The daemon still needs its normal namespace,
cgroup, resource, and account checks. Appending `--check` to the launcher
command checks the config and source paths only.

### ChatGPT sends one request to Codex

1. Call `codex_models_list` for the current provider model and reasoning
   effort options. Use only the configured model with an advertised effort.
2. Call `codex_thread_start` with `workspace: "default"` and a stable
   `request_key`. Call `codex_chat_store` with the returned `thread_id`,
   the approved prompt and a separate stable key. Confirm the task is
   `STORED` and retain the returned `id`.
3. After the owner explicitly approves running that stored request, call
   `codex_chat_queue` for that task ID with its own stable key. The existing
   Codex turn remains read-only and any native approval remains with the
   user. Use `codex_task_get` with the same task ID to read the bounded
   answer once `COMPLETED`. On a lost reply, reconcile that ID. Retain the
   same keys and exact arguments for the same operations.

### Codex sends one question to the open ChatGPT session

1. In Codex, call `chat_mailbox_register_request` with the approved slot
   IDs, question hash and exact non-secret question.
2. In the already open ChatGPT session, explicitly call
   `chat_mailbox_get_request({"selector":"registered"})`. Use the IDs and
   hash returned with the pending question to call
   `chat_mailbox_save_answer` for the approved reply.
3. In Codex, call `chat_mailbox_get_answer` with the same IDs and request
   hash. Reconcile those IDs if a reply is lost. Repeating the same
   registration or answer is idempotent. A conflicting answer is refused.

## Before using the existing private ChatGPT connection

The service owner must verify that the existing connection is limited to
the intended authenticated owner and serves this exact package, prefix and
stdio command. Review the current binding and the scope of the connection,
then verify readiness and the nine-tool catalog from both authorized clients.
Confirm that the intended ordinary ChatGPT session can select the connection
and accept the registered selector in its tool schema. Pause before any writes
when this evidence is missing.

The slot binds content, while the connection controls access. A Tunnel and a
slot ID do not identify the caller. The selector is available through this
stdio frontend. HTTP retains its existing authorization and explicit-ID
contracts. Mailbox use requires an open ChatGPT session and an explicit tool
call. See [existing stdio connection acceptance](installed-acceptance.md#existing-stdio-tunnel-acceptance)
for the owner review of the active source and connection.

## Unreleased: optional Codex task progress (2026-12-24)

On `codex_chat_store` or `codex_task_submit`, set `report_progress` to
`true` to see the latest item category and local receipt time in
`progress` on task reads. At dispatch, this adds a second text item asking
for brief milestone updates in commentary, separate from the exact final
answer. Updates are best-effort. Omitting the option or setting it to
`false` sends only the original prompt. The instruction leaves the stored
prompt, request fingerprint and approval policy unchanged.

Only new starts and completions for the bound running turn count. Before
acknowledgement, a private replay index holds up to 128 hashed turn/item
identities across all candidate turns. If every eligible start and completion
was recorded, binding keeps only matching entries and frees the other slots.
If the index cannot fit at dispatch or the identity limit prevents recording
an event before acknowledgement, progress stays disabled for that turn.
The same applies if the ledger completion reserve prevents recording an
eligible event before or after acknowledgement. The last progress and
deadlines remain unchanged even if space returns or the pipeline restarts.
After binding, a full index ignores new identities but still accepts
completions for recorded starts. It stores no progress text or tool payloads.

The optional `idle_timeout_seconds` requires progress reporting and an
integer from 1 to one less than the existing `timeout_seconds`. Omit it to
keep only the hard timeout. Silence starts at dispatch. Each qualifying
observation before expiry moves the idle deadline at most to the original
hard deadline. The scheduler checks silence only while running. Approval
waits retain the hard deadline. An interrupt leaves the slot held until
terminal evidence arrives. Reuse the same options with the same request key.

### Terminal notifications and answers

Only a `turn/completed` notification for the owned thread and turn can
complete a task through the event stream. A request or response cannot
release the slot. An early completion must match the `turn/start`
acknowledgement. Interrupted history still requires an integer `completedAt`.
Before acknowledgement, a later explicit final snapshot replaces an earlier
explicit final for the same candidate turn. A later sparse snapshot with
the same turn and status cannot erase an earlier explicit final.

After acknowledgement, the pipeline privately retains `final_answer` text
from matching `item/completed` agent messages with valid item IDs. This
works across restarts with progress reporting off. These items neither
reset the idle deadline nor complete the task.

If the terminal snapshot contains even one explicit final, only its
explicit finals supply the answer. This also applies when the snapshot
contains just a subset of the retained IDs. A complete snapshot answer
does not inherit truncation from split delivery.

Within each source the first final for each item ID wins, even
if a replay changes the text. Different IDs keep their original order
and can repeat the same text. Snapshot finals without a usable ID keep
each occurrence. If neither source supplies a final, missing or null
phases retain legacy text order and `answer_phase` is `unknown`.
Commentary and tool content are excluded.

The 4096-byte UTF-8 limit includes separating newlines and excludes any
incomplete character at the cut. Split delivery tracks up to 128 IDs per
owned turn. If another item would exceed that limit or use the ledger
completion reserve, retention stops at the saved prefix. Any cut sets
`answer_truncated` for the selected answer. If even the first item cannot
fit, the prefix stays empty across restarts and after space returns.
Without an explicit snapshot final, the completed task then reports an
empty, truncated `final_answer` and suppresses unphased text.

## Verify locally

```sh
python3 -I -B scripts/source_test_isolation.py --suite focused --module test_first_roundtrip --expected-tests 5
```

The isolated test runs the prepared launch command over stdio, including
the real mailbox store and owner Unix control socket. It substitutes SDK
version metadata and the native Codex peer. The integrated test also uses
a synthetic Router over a separate owner-only Unix socket. The tests establish
local roundtrips, refusal and replay behavior. A real account and ordinary
ChatGPT connection require the separate owner acceptance above.
