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

<!-- Modified 2026-11-22: confirm the Codex model ID before the first binding. -->
<!-- Modified 2026-12-24: document opt-in cold native device recovery. -->
<!-- Modified 2026-12-24: describe the retained pipeline pool generation requirement. -->
<!-- Modified 2026-12-25: lead with explicit GPU+CPU staging and offline diagnostics. -->
<!-- Modified 2027-01-02: delimit the offline shared-lease stdio witness. -->
<!-- Modified 2027-01-02: delimit the offline unresolved-claim witness. -->
<!-- Modified 2027-01-02: document private v2 owner selection and receipt custody. -->
<!-- Modified 2027-01-02: specify tested owner process interruption points. -->

# Prepare a new private LAF runtime

This source-only bootstrap prepares an independent runtime and the standard
plugin configuration. It does not provision working inference backends. All
29 supported tool schemas remain available, but unconfigured operations return
`BACKEND_UNCONFIGURED` without dispatch. Prepare, configure and doctor never
start a service, load a model or contact an account. A separate, explicit
`snapshot-codex` command can copy an existing trusted native executable into
the private prefix. No SDK, model or authentication material is installed or copied.

## Run from the downloaded source

Use Linux with Python 3.12 or later. First obtain the separately pinned SDK using
[the SDK installation guide](laf-sdk-install.md). The interpreter below must
already exist; the bootstrap checks its file metadata, not its package version.
The frontend independently requires MCP SDK1.30.0 when it is actually launched.
Choose a NEW private prefix whose parent already exists. Do not put runtime
state in the source tree or a Codex plugin cache.

For a fresh setup, **start with GPU+CPU**. Prepare the [owner descriptor](#stage-a-new-normal-gpucpu-router)
first. Choose one installed local model explicitly and pin its manifest.
Set `OWNER_DESCRIPTOR` to the absolute path of that private file.

```sh
PREFIX="$HOME/laf-runtime"
SDK_PYTHON="$HOME/.local/share/laf-sdk-1.30.0/venv/bin/python"
BOOT=runtime/integration/laf_bootstrap.py

python3 -B "$BOOT" prepare --prefix "$PREFIX" --sdk-python "$SDK_PYTHON" \
  --router-setup "$OWNER_DESCRIPTOR" --dry-run
```

Review the plan and `router_prerequisites`. The host policy and model checks
validate descriptor fields only. Device access, installed images and weights,
memory reserves, service readiness, VRAM residency and GPU execution remain
`not_probed`. To pin the same descriptor bytes, include
`--router-setup-sha256 "$REVIEWED_SHA256"` in both commands.

```sh
python3 -B "$BOOT" prepare --prefix "$PREFIX" --sdk-python "$SDK_PYTHON" \
  --router-setup "$OWNER_DESCRIPTOR"
python3 -B "$PREFIX/runtime/integration/laf_bootstrap.py" doctor --prefix "$PREFIX"
```

For an unbound runtime without staged Router files, omit `--router-setup` and
its pin from both commands. This is the compatible bare `prepare` path. Use it
for an existing accepted Router or the separate [CPU-only setup](laf-configured-models.md#explicit-cpu-only-router).
Choose the path before creating the prefix.

`prepare` refuses an existing prefix. It copies real runtime source and the
tracked resource/scheduler policies, creates0700 directories and0600 files, and
validates the bundled public policy. It never calls Runner/isolation preparation,
reads or copies account credentials, global AGENTS, existing runtime databases,
model data or caches. Failed preparation removes only its own newly created
partial prefix when that directory identity is still confirmed. Existing files
and permissions are never repaired or replaced.

Omitting `--sdk-python` is allowed for offline preparation. Doctor then reports
an unconfigured SDK, and activation is refused. No missing interpreter or backend
is silently substituted. Prepare a fresh prefix with the intended interpreter;
there is no in-place update command in this version.

## Stage a new normal GPU+CPU Router

The owner-only mode-0600 JSON descriptor contains:
- `host_policy`: the existing [normal HostSupervisor policy](laf-host-supervisor.md#host-configuration-contract)
  with `lease_seconds`, `generation_lock`, `ollama` and `core`. Omit derived
  `state_dir` and `runtime_dir` at the policy root and `mounts` inside `core`.
  The owner supplies the fixed private network, separate container names, exact
  image/owner/UID/GID/device/cap policy, and reviewed local Ollama paths and
  pinned `ollama_provider`. Do not reuse the docs' illustrative zero caps.
- `gpu_model`: one exact local [normal Core Ollama profile](laf-configured-models.md#explicit-core-configuration)
  with its observed immutable manifest and positive `num_gpu`. This becomes
  the only staged raw model ID; no model is automatically selected.
- Optional `npu_host_dir`: a canonical, dedicated owner-only mode-0700 NPU
  service directory. Core mounts the **entire directory** read-only at
  `/npu-agent` and expects `service.sock` there as `/npu-agent/service.sock`.
  Do not use a general runtime directory, a directory holding secrets, or a
  public endpoint. NPU defaults to ON; `"npu_enabled": false` skips the directory
  check, mount and socket path. When enabled, omitting the directory or giving
  a canonical path that does not exist reports NPU unavailable without blocking
  GPU+CPU setup. An explicitly supplied malformed or unprotected path is an
  error. A configured path does not prove NPU readiness.

The [preparation commands](#run-from-the-downloaded-source) above stage
private `router/host.json`, `router/core.json` and their new runtime/state
directories alongside the normal bootstrap files. Preparation never changes
existing Router settings, starts a service, checks hardware, downloads or loads
models, selects a fallback or binds the frontend. The owner must separately
qualify the exact image, fixed private mounts, devices and prerequisites before
using the prepared configuration. After accepting the running Router, use the
existing socket and raw model shown by preparation with `configure-router`.

## Bind existing backends before starting a frontend

Configuration is an explicit local operation, not discovery or provisioning.
Run the commands below only for the backends you intend to use. Leave the
others unconfigured; their schemas remain visible and refuse dispatch. Finish
configuration before starting the daemon or using Router receipts. Existing
bindings cannot be changed or rebound in place. A used runtime, database,
cleanup marker, daemon/runner lock or existing receipt is never adopted, even
if it appears idle. Use a new prefix instead of deleting retained evidence.
For a future Linux device-number change, read [cold native device
recovery](#cold-native-device-recovery) before the first Codex binding.

### Existing owner Router

Obtain the socket and exact profile IDs from your separately operated Router.
The socket must already be owner-controlled0600 under an owner0700 directory,
with the normal trusted ancestry. The command checks only filesystem metadata:
no connect, peer authentication, catalog request, load or generation occurs.

```sh
BOOT="$PREFIX/runtime/integration/laf_bootstrap.py"
ROUTER_SOCKET="/absolute/owner-private/router/service.sock"

python3 -B "$BOOT" configure-router --prefix "$PREFIX" \
  --socket "$ROUTER_SOCKET" --model raw-profile-id --dry-run
python3 -B "$BOOT" configure-router --prefix "$PREFIX" \
  --socket "$ROUTER_SOCKET" --model raw-profile-id
```

Repeat `--model` for an explicit allowlist. These are raw Router profile IDs,
not legacy helper aliases or a promise that a provider is loaded. Later tool
requests retain the real Router peer, catalog, receipt and UNKNOWN/no-replay
guards. A changed socket filesystem identity is refused, not silently rebound.

### Optional existing Codex

The operator must first confirm the source is the native from an already
installed official Codex package, and supply a trusted expected SHA256. Use
the vendor ELF, not npm's JavaScript or symlink launcher. The bootstrap checks
byte identity/drift, not vendor provenance or software safety. The NEW-prefix
native must fit the512MiB bound. A group-writable npm installation is not eligible for direct execution by the
existing native guard. Do not chmod it or weaken that guard. The optional
user-run copy below creates only NEW `PREFIX/bin/codex` with mode0500 under
mode0700; it refuses an existing `bin` destination. It streams at most512MiB,
checks source identity and SHA256 before/copy/after, verifies the protected
copy, and never executes it. Original bytes and permissions remain unchanged.
Use a trusted expected hash: the ELF header and a matching hash alone do not
prove publisher identity or a supported version. Never put this private binary
or prefix in the source marketplace ZIP.

```sh
INSTALLED_NATIVE="/absolute/path/to/trusted/native/codex"
NATIVE_SHA256="replace-with-trusted-64-lowercase-hex-digest"
INSTALLED_CODE_MODE_HOST="/absolute/path/to/matching/native/codex-code-mode-host"
CODE_MODE_HOST_SHA256="replace-with-trusted-companion-sha256"

python3 -B "$BOOT" snapshot-codex --prefix "$PREFIX" \
  --source "$INSTALLED_NATIVE" --sha256 "$NATIVE_SHA256" \
  --code-mode-host-source "$INSTALLED_CODE_MODE_HOST" \
  --code-mode-host-sha256 "$CODE_MODE_HOST_SHA256" --dry-run
python3 -B "$BOOT" snapshot-codex --prefix "$PREFIX" \
  --source "$INSTALLED_NATIVE" --sha256 "$NATIVE_SHA256" \
  --code-mode-host-source "$INSTALLED_CODE_MODE_HOST" \
  --code-mode-host-sha256 "$CODE_MODE_HOST_SHA256"
NATIVE="$PREFIX/bin/codex"
CODE_MODE_HOST="$PREFIX/bin/codex-code-mode-host"
```

Before the first LAF binding, use your already signed-in official Codex CLI:
open a normal interactive session, enter `/model`, and inspect the choices
shown for that account. The [official command guide](https://learn.chatgpt.com/docs/developer-commands#built-in-slash-commands)
documents the picker and `/status`. If you select a candidate, `/status` shows
the active model; record its exact model ID, not only a display label, then exit
without submitting a prompt. This uses the normal account/cache path and does
not require LAF, a new login, an API key, or a model generation. It can change
the interactive session's selected model. No fixed example ID is guaranteed
for every account. If the UI does not expose a raw ID, use the official
app-server `model/list` metadata interface described in the
[app-server reference](https://learn.chatgpt.com/docs/app-server). Use the
selected entry's `model` field as the raw model ID. Do not guess an ID from a
role alias or run a diagnostic generation to discover one.

Set `CODEX_MODEL_ID` in the same shell to the exact raw ID you recorded. Both
commands require a nonempty value. To allow additional verified IDs, repeat
`--model` for each one.

```sh
python3 -B "$BOOT" configure-codex --prefix "$PREFIX" \
  --native "$NATIVE" --sha256 "$NATIVE_SHA256" \
  --code-mode-host "$CODE_MODE_HOST" --code-mode-host-sha256 "$CODE_MODE_HOST_SHA256" \
  --workspace "$PREFIX/workspace" \
  --model "${CODEX_MODEL_ID:?Set CODEX_MODEL_ID to the confirmed raw model ID}" --dry-run
python3 -B "$BOOT" configure-codex --prefix "$PREFIX" \
  --native "$NATIVE" --sha256 "$NATIVE_SHA256" \
  --code-mode-host "$CODE_MODE_HOST" --code-mode-host-sha256 "$CODE_MODE_HOST_SHA256" \
  --workspace "$PREFIX/workspace" \
  --model "${CODEX_MODEL_ID:?Set CODEX_MODEL_ID to the confirmed raw model ID}"
```

The observed Codex 0.167.0 Code Mode tool path starts the sibling
`codex-code-mode-host`. Copying only the main ELF can leave model proposals
available while workspace tools fail with ENOENT. Select a matching trusted
companion and its expected digest before the first snapshot, then pin it in
the first Codex binding as shown above. The copy validates both source files
before creating the NEW destination and rolls back only its own new files on
failure. It never executes a source or installs a package.

Both copied ELFs are private mode0500. The immutable binding retains the
companion path, identity and digest; executor preparation checks them again.
A changed, replaced or missing selected helper refuses before native dispatch.
A new binding that explicitly selects no helper refuses if an unpinned sibling
later appears. Old bindings without the optional field retain their documented
legacy behavior. For metadata-only use, or releases without this companion,
omit both companion flags from each command. Do not add a helper or rebind a
used prefix in place; prepare a NEW prefix.

The helper flags also apply when `configure-codex` imports a private schema2
policy. Copying or binding the files does not verify their version pairing,
an account, model execution, maximum resource profiles or every package asset.
The release's other prerequisites, including supported host Bubblewrap, remain.

Skip the copy when existing protected native and selected helper paths already pass their guards;
set `NATIVE` and `CODE_MODE_HOST` to those paths. Configuration never executes a version/account probe,
reads or copies authentication, global AGENTS, model data or existing databases.

After the guarded daemon and frontend are connected, call LAF
`codex_models_list` before starting a thread or task. This freshly revalidates
the operator allowlist against provider model/effort advertisements. It does
not reuse the picker observation as entitlement, execution, billing or quota
proof; unknown or unavailable entries remain unselectable. With this initial
immutable binding flow, an incorrect allowlist needs a new prefix, not JSON
editing or reuse of an uncertain ledger. Configuration is operator intent,
not entitlement or execution proof; the connected `codex_models_list` still
fetches fresh provider advertisements and effort options and retains unknown/
unavailable states. Per-call efforts are exact advertised strings, not a new
bootstrap enum or alias map.

The canary mode above uses only `PREFIX/workspace` (`default`).
The existing pipeline enforces read-only sandboxing and on-request approvals.
Its finite schema1 HostGateway policy has concurrency1, four thread records,
sixteen task records and a120s turn budget. This does not change ordinary
`maximum_sessions=8`, claim eight Codex turns, or establish provider quota.

#### Cold native device recovery

This is an opt-in procedure for an already used, stopped prefix. It requires
the new bootstrap and executor from the start. During initial setup, add
`--pin-native-filesystem` to both `configure-codex` commands above. Select
both trusted ELFs. Save the two independent trusted digests and the final
`binding_sha256` printed after the last backend configuration outside the
prefix. The digest covers the entire raw binding, including other backends.
Keep it with the reviewed installation record.

Only `configure-codex` accepts `--pin-native-filesystem`. For one ordinary
slot, use `prepare --single-ordinary-slot` on a new prefix, then follow the
separate native snapshot and `configure-codex` steps above. This selects
the integrated profile. `prepare --first-roundtrip` binds Codex during
preparation and cannot record the origin. You cannot add it afterward.

The option records the kernel boot ID and a shared, nonzero 128-bit
filesystem UUID from Linux `FS_IOC_GETFSUUID` on both open files. Each file
must have a single link and protected ancestry. Unsupported filesystems
refuse. A UUID cannot distinguish cloned filesystems with duplicate UUIDs.
Use only a trusted host and private storage with unique UUIDs. The owner,
kernel, mount configuration and installed source remain trusted. The local
receipt is an owner record, not a signature or a defense against a malicious
owner replacing files between verification and execution.

After a reboot, use the following procedure only when both device numbers
changed together and you can independently confirm the same installation.
Stop clients, services and workers first. Leave all files and permissions
intact. Use the saved values, never freshly calculated replacement pins.

```sh
BOOT="$PREFIX/runtime/integration/laf_bootstrap.py"
python3 -B "$BOOT" recover-codex-device --prefix "$PREFIX" \
  --binding-sha256 "${BINDING_SHA256:?Trusted final binding digest required}" \
  --sha256 "${NATIVE_SHA256:?Trusted main digest required}" \
  --code-mode-host-sha256 "${CODE_MODE_HOST_SHA256:?Trusted helper digest required}" \
  --dry-run
```

Review the reported old and new device numbers, ledger digest and
`pool_sha256` with the installation record. Only for
`planned`, set `PLAN_SHA256` to that reviewed plan's digest and run once.

```sh
python3 -B "$BOOT" recover-codex-device --prefix "$PREFIX" \
  --binding-sha256 "$BINDING_SHA256" --sha256 "$NATIVE_SHA256" \
  --code-mode-host-sha256 "$CODE_MODE_HOST_SHA256" \
  --plan-sha256 "${PLAN_SHA256:?Reviewed plan digest required}"
```

The original paths, UUID, inode, UID, mode, size, nanosecond mtime and ctime,
ELF headers and both hashes must match. The operator takes the prefix,
daemon, runner, pool and every physical slot lock. It requires the original
policy hash, a released cleanup marker, terminal pipeline tasks, settled
operations, reconciled threads and an empty ordinary task and dispatch
history. Queued, held and uncertain work blocks recovery. Missing evidence,
SQLite journals or migrations, legacy service state and shared resource
policies also block it. A local check cannot prove external grants released.
Do not clear slots, change task states or delete evidence to pass these gates.

Recovery requires an existing private `leases/pool-generation.lock` with a
nonempty schema 1 record of at most 4096 bytes. Its generation and slot count
must match the target prefix's effective **pipeline-enabled** legacy settings.
The default uses the copied scheduler and runner limits. The one-slot profile
also checks its pinned input files and includes the exact bootstrap binding
digest in the generation. Ordinary-only generations and resource admission
policies cannot authorize recovery. Recovery cannot establish when the pool
record was first written or prove the history of the default settings.

Under the exclusive pool lock, the schema 2 plan binds `pool_sha256` to the
record's exact bytes and file identity, including the inode and nanosecond
timestamps. Reformatting or replacing the file invalidates a reviewed plan.
The operator rechecks this evidence before and after linking the receipt.
It never creates, repairs or adopts a pool generation. Older receipts without
pool evidence cannot be upgraded.

Publication links one synced private anonymous file into the runtime as
`codex-native-recovery-<boot-id>.json` without replacing anything. This
requires Linux `O_TMPFILE`, procfs descriptor links and directory sync.
No binding, policy, task, existing receipt or credential is rewritten.
After interruption keep everything stopped and inspect again with
`--dry-run`. An identical published plan reports `already_recovered`.
An absent receipt requires fresh review. A failure after linking can leave
a receipt in place. If inspection fails or durability is uncertain, stop
for reconciliation. Never edit or remove a receipt.

For a current-boot receipt, the pipeline daemon checks the existing generation
under a shared lock before ordinary idle adoption can run. It retains that
lock instead of rewriting the record. The executor checks the receipt,
binding digest, ledger identity and native pair at startup and before
connecting, checking the locked pool evidence on both sides of native
verification. Changed evidence blocks receipt use. Ordinary idle adoption
outside this recovery path remains unchanged. The ledger
can advance during normal use. A subsequent boot with a device number
different from the original pin requires another explicit review. An exact
original match needs no receipt. No command here starts a service.

**Legacy migration boundary.** An older binding lacks trusted pre-reboot
filesystem and boot evidence. Even matching hashes cannot reconstruct it.
Exact legacy matches continue to work. For drift, preserve the old prefix
offline and prepare a separate new prefix with the opt-in binding. Do not
copy old databases, reissue pending requests or install a newer executor
over an old prefix. Retaining legacy history in a runnable prefix would
require a separately reviewed migration with independent pre-reboot evidence,
an idle-state check, an explicit mapping of old and new policy and receipt
identities, and crash-safe commit and rollback. This command does not perform
that migration.

### Optional single ordinary slot on a new prefix

To keep the reference deployment to one ordinary worker, add
`--single-ordinary-slot` to the existing `prepare` command for a **new** prefix,
including its dry run. Leaving it out keeps the existing default. This is not
a Codex account setting or a replacement for the separate Codex pipeline
concurrency policy.

The option selects the legacy scheduler with one slot, without changing its
stock CPU, RAM, PID, or other limits. The pipeline-enabled whole-pool check
still needs at least 8.25 GiB of Linux `MemAvailable` with the shipped limits
(6 GiB controller + 2 GiB runner + 256 MiB worker). This is an admission
threshold, not the VM's configured RAM or proof that any request will start.
Dry run reports the computed threshold without probing hardware or starting a
backend. Source files remain byte-for-byte unchanged. Copied input drift
refuses; generation changes still fence active daemons and workers.

The choice is immutable through the supported interface. It cannot be combined
with `configure-resource-policy` on the same prefix, or applied to an existing
prefix. Do not edit or restore a binding marker manually; use a new reviewed
prefix to change modes. This option does not reserve resources or configure a
backend.

### Import an explicitly selected operator schema2 policy

Modification notice (2026-11-15): an existing-host deployment can instead import
an actual operator-selected schema2 policy. This mode preserves its validated
workspace paths, model allowlist and numeric bounds without filling defaults or
translating the canary profile. The source must be a non-secret, regular,
single-link owner0600 JSON file under protected symlink-free ancestry. It must
fit16384 bytes and pass the existing pipeline policy validator. Workspaces must
already exist; the import creates none.

    OPERATOR_POLICY="/absolute/selected/private/pipeline-policy.json"
    POLICY_SHA256="replace-with-reviewed-raw-file-sha256"
    python3 -B "$BOOT" configure-codex --prefix "$PREFIX" \
      --native "$NATIVE" --sha256 "$NATIVE_SHA256" \
      --policy-file "$OPERATOR_POLICY" --policy-sha256 "$POLICY_SHA256" --dry-run
    python3 -B "$BOOT" configure-codex --prefix "$PREFIX" \
      --native "$NATIVE" --sha256 "$NATIVE_SHA256" \
      --policy-file "$OPERATOR_POLICY" --policy-sha256 "$POLICY_SHA256"

Select exactly one mode: policy-file/hash or canary workspace/models. Native
path/hash remain mandatory. The policy hash above pins raw source bytes,
including formatting; it is not the canonical embedded-policy hash or a model
catalog projection. Readiness/capability output cannot reconstruct the missing
source policy. Source identity, bytes and workspace validation are checked again
before atomic publication. The final binding has its own16384-byte bound.

Writable source ancestry remains refused before policy bytes are read. An owner
may separately authorize an exact-byte export to a NEW protected location,
pinned to a trusted raw-file hash and verified source identity, with a private
provenance receipt. Keep the original bytes/permissions unchanged. This is an
explicit owner-produced input, never an automatic fallback, ACL assumption or
permission repair by the importer. The exported file must pass the same normal
protected-path, type, owner, size, hash and policy checks above.

The private binding embeds the validated policy and its source provenance.
Later source-file edits or deletion do not change that snapshot. Existing
frontends and gateways still fence binding mutation; updates require a NEW
prefix. No old database, thread, task, receipt, grant, credential, ACL or outbox
is imported. Preparation/configuration performs no account or model request.

daemon-command reports the imported policy schema and concurrency field. That
field is a legacy pipeline ceiling; resource-mode capabilities report null count
limits instead. Never treat the imported number as resource admission, provider
quota, measured capacity or a fixed LAF concurrency goal. This import does not
select ordinary scheduler/resource policy, measured vectors or provider evidence.
Use the separate resource-policy selection below. The copied scheduler source
remains byte-pinned; do not edit it to force resource mode or weaken
package/runtime verification. A new prefix still shares the OS account resource
ledger and cannot discard ownership or UNKNOWN grants.

Fresh provider model/effort discovery and normal owner/resource/uncertainty
admission precede execution. Actual stdio Tunnel/client acceptance is separate
from import success. Future OAuth/HTTPS receiver acceptance is an additional
gate when that transport is deliberately selected.

### Select private resource scheduler policy

Modification notice (2026-11-15): before any database, daemon or receipt use,
an operator can select a complete private scheduler document whose nested
resource_admission has schema2 or schema3 and admission_mode resources. It must
omit maximum_sessions and pass the selected resource/controller/provider
validators. Schema2 retains the finite-quota contract. Schema3 selects the
explicit [provider-feedback contract](provider-feedback-admission.md) for the
pipeline and bounded ordinary Runner without inventing a provider concurrency
limit. No top-level schema field or inferred resource values are added.

    RESOURCE_POLICY="/absolute/selected/private/scheduler-policy.json"
    RESOURCE_SHA256="replace-with-reviewed-raw-file-sha256"
    python3 -B "$BOOT" configure-resource-policy --prefix "$PREFIX" \
      --policy-file "$RESOURCE_POLICY" --policy-sha256 "$RESOURCE_SHA256" --dry-run
    python3 -B "$BOOT" configure-resource-policy --prefix "$PREFIX" \
      --policy-file "$RESOURCE_POLICY" --policy-sha256 "$RESOURCE_SHA256"

The same protected owner0600, single-link, no-symlink descriptor reader retains
raw bytes, their expected SHA256 and provenance in the immutable backend
binding. The source document has its own16384-byte bound; the whole binding
must also fit16384 bytes. An oversized binding refuses without publication.
The original packaged scheduler-config.json and executable source stay intact.
Later source-policy edits/deletion do not change the selected snapshot.

Selection alone enables none of the seven backend groups and performs no
native/account probe. Ordinary execution in schema2 or schema3 needs its
verified controller/worker/client ceilings and explicit backend prerequisites;
it needs no pipeline profile. The Codex pipeline remains a separate binding and
requires a schema2 pipeline policy plus its finite local
pipeline/controller profile when activated. That pipeline-policy version is
distinct from the nested resource-admission schema. Daemon foreground, workers, limit checks, HostGateway
and standalone all select through the same copied private_codex project;
HOME/environment variables cannot select another resource policy. Raw policy
and provenance are private inputs, not MCP configuration or diagnostic output.

The scheduler generation includes the exact binding digest. Value, provenance
and whitespace changes fence a live generation. Missing/malformed bootstrap
markers also refuse in a fresh process. A valid older unselected record without
a scheduler field retains legacy configuration for compatibility; a fresh read
alone cannot attest that such a record was not manually restored. Manual
binding edits/rollback are unsupported. Preserve the accepted binding digest
and old mode-pinned ledger; never adopt another mode by restoring an old marker.
Updates require a new unused prefix and normal reviewed generation adoption. Configuration does not
open the shared resource ledger, probe an account/controller, calibrate a model,
or establish provider entitlement. Schema2 unknown/expired finite quota refuses;
schema3 applies its explicit provider-feedback rules while external capacity
remains unknown. Missing ownership, model or local resource evidence still
refuses normal admission. See [resource calibration](resource-calibration.md).

### Optional owner-daemon metadata

Modification notice (2026-11-15): add explicit configuration of the three
orchestrator metadata tools in the portable profile. Configure this before any
daemon/database/receipt use, just like the other bindings:

    python3 -B "$BOOT" configure-orchestrator --prefix "$PREFIX" --dry-run
    python3 -B "$BOOT" configure-orchestrator --prefix "$PREFIX"

This binds the existing owner-control-socket protocol to this prefix's own
runtime. It does not connect a socket, adopt another runtime, start a service,
create a task-write policy or submit work. Doctor reports configured but
unprobed until the separately launched daemon is checked.

With this binding and an existing SDK, daemon-command can emit ordinary metadata
mode without a Codex native binding or account probe. When Codex is explicitly
bound, it retains the pinned native and pipeline opt-in. Existing scheduler and
resource configuration is unchanged. Ordinary tasks and Codex pipeline tasks
have separate ledgers: an empty ordinary list is valid while Codex history
exists. See [backend selection](backend-configuration.md) for the other groups.

### Atomic configuration and explicit daemon launch

Modification notice (2026-11-15): added a read-only admission observation and
linked the repeatable installed-package acceptance path.

The private runtime's `unconfigured-backends.json` becomes one schema2 record
containing both bindings and their pinned snapshots. Publication uses one
atomic replacement. The copied plugin configuration stays an immutable anchor,
including when activation happened before configuration. New frontends read
one consistent record; existing sessions refuse changed snapshots. Do not
manually repair JSON, remove deny-all state, or retry a possibly published
change after an error. Read doctor output first; no rollback or automatic
replay is attempted after publication uncertainty.

```sh
python3 -B "$BOOT" doctor --prefix "$PREFIX"
python3 -B "$BOOT" admission --prefix "$PREFIX"
python3 -B "$BOOT" daemon-command --prefix "$PREFIX"
```

`daemon-command` only prints the existing guarded user-run command. Review its
paths, then run it explicitly if Codex execution is intended:

```sh
"$SDK_PYTHON" -B "$PREFIX/runtime/private_codex/src/runner.py" \
  --runtime "$PREFIX/runtime/private_codex/.runtime/main" \
  --codex "$NATIVE" --allow-codex-pipeline daemon
```

This is not an automatic start or service installation. The existing normal-host,
namespace tools, user bus, cgroup, resource, ownership and cleanup admission must
pass. No permission denial is repaired or bypassed. Ordinary daemon preparation
can create its own new runtime state and inherit legitimate normal user
instructions; the Codex gateway uses the normal existing account/cache and
legitimate refresh path. Configuration does not promise synthetic-only context
or change account settings. Other optional backends stay denied.

The admission command starts nothing and reads no credentials. It reports the
existing normal-host guard and whether the prepared prefix can be verified.
It can also run before preparation, when prefix verification remains blocked.
A passed host guard is only one prerequisite: namespace, cgroup, user-bus,
resources, daemon, SDK and account execution still need verification. A
sandboxed context, untrusted ancestry or refusal is not repaired by changing
permissions, disabling guards or choosing another transport. Use the supported
normal operator-host path.

## Connect the standard plugin lookup

The Codex marketplace/cache copy contains source only. The ordinary launcher
reads `~/.config/laf/plugin.json`; the following explicit command creates that
NEW0600 file and any missing0700 parent directories. It refuses an existing file
or symlink. It does not register a plugin or modify Codex settings.

```sh
python3 -B "$PREFIX/runtime/integration/laf_bootstrap.py" activate-config \
  --prefix "$PREFIX" --dry-run
python3 -B "$PREFIX/runtime/integration/laf_bootstrap.py" activate-config \
  --prefix "$PREFIX"
python3 -B launcher.py --check
```

The schema2 configuration points to the copied runtime source outside the cache.
Its historical profile label remains `integrated-32`; it is not the current tool
count. Existing schema1 configurations and their explicit endpoint/model guards
remain supported unchanged. `--check` is static: it does not establish SDK,
account, daemon or model readiness.

For a separate manual MCP registration, an explicit command is also available:

```sh
python3 -B "$PREFIX/launcher.py" --config "$PREFIX/plugin.json"
```

That last command starts the stdio frontend when run by an MCP client, not by
prepare or doctor. The client supplies MCP initialization and tools requests.
Use the normal source-plugin installation instructions for Codex registration;
never include this private prefix/configuration in a plugin upload or archive.

## What is ready, and what is not

Doctor reads the prepared files without opening databases or contacting services.
Its `router_prerequisites` reports the binding and model allowlist as
`unconfigured` until the owner binds the accepted Router. After binding,
`configured_not_probed` means that the private binding record passed validation.
Doctor does not infer the running provider or GPU use from staged files.
It validates the private runtime anchor and pinned policy and reports static
interpreter/tool presence. SDK version, account availability, Linux namespace/
cgroup admission and service readiness remain unprobed. `execution_ready=false`
is intentional, not an assertion that the services have failed.

The initial operator file `unconfigured-backends.json` leaves the ordinary
orchestrator, mailbox, mailbox grants, Codex pipeline, experiments and Router
unconfigured. The [fixed mailbox setup](backend-configuration.md#one-fixed-mailbox-slot-in-the-private-stdio-frontend)
can explicitly bind one owner-selected non-secret question slot for this
private stdio frontend. It does not enable grants or wake either client.
Missing optional configuration keeps the corresponding backend disabled.

The binding commands above record operator configuration. Verify backend
execution separately from catalog discovery or a metadata check, and confirm
native aliases and effort tokens through discovery. Core/Router and the OpenAI
account remain separate prerequisites. The daemon, owner, resource and
uncertainty rules still govern execution. The offline tests use fake native
bytes and peers, with no daemon start, account, model or clean-host provisioning. Existing
empirical loader/model evidence belongs to its recorded source cohort; it is
not silently generalized to this new bootstrap.

The self-contained policy is an exact licensed public snapshot, not a fabricated
legacy policy or local Git checkout. See [policy provenance](bootstrap-policy-provenance.md).

After installation, use the [bounded installed-package acceptance runner](installed-acceptance.md).
It checks the exact archive/cache and copied runtime, separates catalog
inspection from an explicit local job and optional Codex task, and preserves
private receipts and request keys across interruption. This is an existing-host
acceptance path, not clean-host provisioning.


## Observed frontend installation

Source commit [`ad0b133`](https://github.com/y-ooya-ipp/laf/tree/ad0b13316f2fabcad751fb834bdb0c32a2f38bb3)
was prepared into a new private prefix and activated in a new isolated Codex
HOME. Official Codex 0.167.0 installed the plugin, and the actual loader used the
existing SDK 1.30.0 to advertise the exact 33 schemas with version 0.1.0. Source,
cache and copied-runtime checks passed; owned cleanup completed normally.
See the [curated validation record](validation/bootstrap-frontend-20261113.json)
and [pull request checks](https://github.com/i-pp/laf/pull/12/checks).

All seven backends remained explicitly unconfigured. This accepts the new-prefix
frontend installation path, not dependency installation on a clean operating
system, configured backend actions, account/model readiness or live deployment.
Resource observations were sampled, not proof of zero pressure or attribution
to a particular process. Later documentation-only additions are not a rerun of
their whole-source ZIP.

## Managed generation inspection (#60, deny-only)

The private `runtime/integration/laf_managed.py` command reserves the path
component `.laf-managed-v1`. Use the trusted source package that prepared each
generation, with Python 3.12 or later and `-B`. The existing bootstrap CLI and
the 29-tool integrated profile remain separate. No managed command starts a
frontend, daemon, provider or model.

* `prepare --prefix P` requires a new owner directory and a new generation.
  P must be an absolute protected path ending in
  `.laf-managed-v1/<32 lowercase hex digits>`. Choose a disposable private
  parent outside the package, plugin cache and all existing installations.
  Reuse the same owner directory only with `prepare --prefix Q --owner-pin H`,
  a different new generation and the first result's `evidence.owner_pin`.
  Preparation takes an exclusive nonblocking lock. It never creates a missing
  lock in an existing owner directory. An interrupted preparation can leave
  an unusable private tree. There is no automatic retry, reuse or repair.
* The new schema 3 `plugin.json` identifies the managed profile, owner,
  generation and source digest. A separate private runtime denial marker
  contains the same source-bound profile metadata and is pinned in preflight.
  Its private runtime contains the exact
  integration and private Codex sources, policy and unconfigured binding.
  The independent public Router and service programs are omitted. There is
  no SDK selection or activation command for this profile.
* `preflight --prefix P --receipt-pin R` holds the existing common shared
  lock through read-only validation and source rechecks. These are sampled
  observations, not a continuous snapshot; the trusted source must not be
  changed during preflight. It always exits 1 with
  `status=blocked` and `execution_ready=false`. Only an exact match reports
  `selector_verified=true` and `MANAGED_EXECUTION_DISABLED`. Missing evidence,
  contention, PREPARED, a retired generation, drift or ambiguity cannot
  authorize execution. These v1 commands never issue a selector or receipt.

The offline test peer supplies two private, single-link 0600 files beside
`common.lock`. `selector.json` is exactly the preparation evidence object
(`schema` 1, `owner_pin`, `generation`, `generation_pin`). `receipt.json` is
the same object plus `phase` equal to `COMMITTED` and `selector_pin` equal to
the selector file pin. Both use sorted compact JSON, without a trailing
newline. A file pin is SHA-256 of the canonical JSON array containing
`backend_state.file_identity` and the hex SHA-256 of the raw bytes. R is the
independently retained receipt file pin. A reader cannot prove a producer
performed durable writes or determine freshness from the files alone.
See `scripts/test_managed_generation.py` for the bounded, fsynced fixture.
The owner inventory is limited to 125 generation directories and those three
control files. The generation pin covers the entire fresh layout, including
file and directory identities. Extra state, including any ledger, is refused.

The reserved layout blocks normal entry even if a marker or backend binding
disappears. Explicit managed profile metadata and the independently pinned
private runtime denial marker each also refuse after a simple prefix rename.
The explicit profile is sufficient even when the daemon source or runtime
directory is missing; duplicate or contradictory top-level marker fields do
not erase the refusal signal. Ordinary public metadata is not a private profile.
The guard checks the executing project and supplied paths, but preflight still
requires the original protected owner root and pins. Removing both signals and
renaming a copy can make it indistinguishable from an intentionally unmarked
legacy installation; arbitrary modified copies, mount aliases and independent
legacy executables are outside this supported contract. In particular, unmanaged
e9b101e has no such fence. Leave old prefixes untouched.

The offline tests also hold a shared lock across preflight and a real
`StdioTransport` session with a fixed pipe client and an in-memory adapter.
The client checks discovery and makes a synthetic status request. Only the
test process creates these endpoints. A separate child inherits the same open
file description to verify exclusion after the parent closes its copy.
The tests use independent nonblocking exclusive opens to check contention.

A drain timeout can return status 1 while a worker is still active. The
witness retains its lock until the workers join, the client is reaped and
both in-memory adapter resources are confirmed closed. A partial-close
fixture leaves the secondary stream open after closing the audit stream.
Unresolved reap, join or close conditions
prevent final settlement; independent safe cleanup steps are still attempted.
The final pin recheck precedes FD close; settlement errors are reported,
not treated as success. A lost reply gives no permission to replay.
These observations cover only the known fixture resources while the test
process lives. File locks alone cannot preserve uncertainty across a crash.

A separate test-only fixture appends an unresolved claim before the fixed
pipe peer is allowed to issue its synthetic request. File and directory sync
precede dispatch. The observer retains independent record pins; the peer
exits before dispatch, after receiving the response without forwarding it
to the observing parent, or after forwarding that response before settlement.
The latter two both have a completed synthetic effect; this does not witness
loss before the peer itself receives the terminal response.
After the last shared FD closes, an independent exclusive observation can
classify the retained claim, but cannot issue or replay a request. Missing,
partial, mismatched and unverified records also refuse any new work. Exact
terminal evidence, joined workers, a reaped peer and two closed adapter
resources precede a separate append-only settlement. The original claim
remains. Both extra files are intentionally refused by actual preflight.
These observations model peer loss in a disposable process with an observing
parent; they do not prove whole-host crash recovery, persistent pin custody,
production reconciliation or permission to switch generations.

Managed execution remains disabled. Production handoff would require a
durable claim for unresolved work, a reconciliation protocol, and a versioned
contract separating mutable state from the exact fresh generation pin.
Ownership across daemon children, standalone exec and provider cleanup remains
unverified. Runtime switching, rollback, legacy adoption and history transfer
remain unsupported.

### Private owner selection v2 (execution disabled)

Use the same trusted, unmanaged source package and Python 3.12+ with
`-B` throughout. The commands below are arguments to
`python3 -B runtime/integration/laf_managed.py`. They select metadata for
exactly two new, pristine, denied generations in order. They never configure,
start or switch a runtime. All results include `execution_ready=false`.

1. Run `owner-source`. Review and retain its `source_pin` (S) for the private
   and integration payload, launcher and notices. Keep the package unchanged.
2. Run `owner-prepare --first P --second Q --anchor D --source-pin S`.
   P and Q end in the same **new** `.laf-managed-v1` directory followed by
   distinct 32-character lowercase hex names A and B. D is an explicit
   **new directory outside the reserved tree** for independent receipts.
   Use absolute paths outside the package and plugin cache, with existing
   owner-controlled parents and protected, symlink-free ancestry. Review
   and retain both `candidates` in order, including their `generation_pin`
   values H1 and H2, and the sequence-zero `receipt_pin` and `current_pin`.
3. For each selection or inspection, repeat the four preparation options
   and supply `--first-pin H1 --second-pin H2 --receipt-pin R --current-pin C`.
   R and C must come from the last acknowledged preparation or selection.
   Keep them separately under owner control. Use distinct 32-character
   lowercase hex operation IDs X and Y.
   * `owner-select --sequence 1 --generation A --operation-id X` uses the
     sequence-zero pins. Retain the returned sequence-one pins.
   * `owner-select --sequence 2 --generation B --operation-id Y` requires
     the sequence-one pins. Retain the returned sequence-two pins.
   * `owner-inspect --sequence 2 --operation-id Y --generation B` uses the
     sequence-two pins and reports `selected`. With the same inputs and
     `--generation A` it reports `retired`. Both return the verified ordered
     history. Immediately after step one, inspect A with sequence 1, X and
     the sequence-one pins. Inspection never issues or advances evidence.

The reserved root contains A, B, `common.lock` and `control-v2`. This last
directory makes v1 refuse the inventory. D/0.json binds the schema, exact
root, control directory, lock, anchor, source and both fresh tree seals.
Each selection holds the same existing nonblocking exclusive lock through
final verification. Inspection holds a shared lock. Under `control-v2` the
writer exclusively creates N.prepared.json with the prior selection and
intended selector, then N.selector.json, then N.committed.json. It finally
appends D/N.json with the exact commit and its file pin. Each file and its
parent are synced before advancing. Records are canonical compact JSON of
at most 4096 bytes. Both selectors and their proofs remain intact. The
caller fixes the sequence. No directory scan chooses a current selector.

R pins the external receipt file using the file identity and bytes described
above. C additionally binds R and the current identities of both journal
directories. Selection and inspection recheck both entire trees, all records
and exact inventories. A missing or stale input, contention, changed identity,
unknown claim, partial write or mismatch returns `ambiguous` and exit 1.
A successful metadata command exits 0. If acknowledgement or pin custody is
lost, stop. Never derive replacement pins from visible files, replay the
operation, delete partial evidence or repair a lock. There is no recovery or
rollback command. This assumes a trusted owner UID and filesystem sync and
locking semantics. It provides no protection against a malicious owner and
no proof of runtime quiescence, data migration or service readiness.

Offline tests stop a child immediately after real `fsync` calls. During
preparation they stop after syncing the owner root for A, before B exists,
or after syncing D for `0.json`. During the first selection they stop after
syncing `control-v2` for `1.prepared.json` or D for `1.json`. In each case
the child returns no pins. Fresh processes refuse inspection and retries
with missing or previously acknowledged pins, and existing candidates
remain blocked. The second selection covers both file and parent syncs
for all four records. These tests cover process loss, not power failure.

### Private owner metadata qualification v3 (execution disabled)

Modified 2027-01-02. This offline operation checks the selected generation
and its receipt once. A `qualified` result still has `execution_ready=false`.
It grants no permission to start a runtime, invoke a provider or switch a
service. Use the trusted, unchanged, unmanaged source and interpreter from
the v2 instructions. The verifier requires Linux procfs and Python 3.12+.
The owner UID, source, interpreter and filesystem are trusted as in v2.

Use `owner-source` and the same explicit path, source, generation and receipt
options described above. Both the reserved root and external directory D
must be new. The v3 control directory is `control-v3`. The unsuffixed v2
commands retain their own inventory. Neither version adopts the other.

| Command | Required prior result | Result to retain |
| --- | --- | --- |
| `owner-prepare-v3` | Reviewed source pin | Both candidates and sequence-zero pins |
| `owner-select-v3 --sequence 1 --generation A --operation-id X` | Preparation | A selection |
| `owner-qualify-v3 --sequence 1 --generation A --operation-id U` | A selection | A qualification |
| `owner-select-v3 --sequence 2 --generation B --operation-id Y` | A qualification | B selection |
| `owner-qualify-v3 --sequence 2 --generation B --operation-id V` | B selection | B qualification |

X, U, Y and V must be distinct 32-digit lowercase hex IDs. Each step after
preparation requires the original four preparation options, both candidate
pins and the exact `--receipt-pin` and `--current-pin` retained independently
from the preceding result. For read-only `owner-inspect-v3`, repeat those
options with the latest acknowledged pair, sequence and operation ID.
Specify the selected generation to see `selected` or `qualified`, or A after
B's selection to see `retired`. Inspection never starts a verifier.

For sequence N the owner appends `N.claim.json` to the control directory
and then to D. The external copy includes the control file pin. The claim
binds the qualification and selection IDs, source and generation evidence,
and both the file pin and SHA-256 of the canonical D/N.json bytes. The
owner syncs each file and its directory and rereads the evidence before
launch. The child inherits the same exclusive lock description and only
the standard streams besides it. The parent keeps its descriptor through
reap and publication. Neither explicitly unlocks the shared description.

The fixed child re-executes the current interpreter via `/proc/self/exe`
with isolated imports, no site initialization and an empty environment.
It imports the verifier from the trusted source. The copies in A and B
are read as data. The child independently reconstructs the source pin,
both generation seals, selection history and anchored claim. Request and
response are each limited to 4096 bytes. The verifier has a 256 MiB
address-space limit, 10 CPU seconds and a 20-second wall deadline.
The parent starts its deadline before launch. On timeout it attempts
termination and waits up to five more seconds. This bounds monitoring
and the final wait. The OS may delay termination.

The parent collects the exit status with `os.waitpid` and decodes it with
`os.waitstatus_to_exitcode`. Only an exact reply, a successful exit, closed
pipes and fresh verification permit appending `N.terminal.json` in the control
directory and then D. The external receipt includes the terminal file pin.
All earlier files remain. Even after every descriptor closes, an incomplete
claim fences both qualification and the next selection. On ambiguity or
loss of acknowledgement, stop. There is no caller-supplied completion,
pin recovery, automatic retry, repair or rollback. This protocol does not
establish power-loss recovery or runtime ownership beyond this fixed child.

The isolated managed suite expects 66 tests under the existing 600-second
runner limit. Five new cases use disposable journals. One exits a separate
owner while the unchanged child waits on a fixture input pipe. A Linux
pidfd tracks the child. Independent shared and exclusive lock attempts
must fail until input closes and the child exits.

Three cases add test code after the verifier writes its reply. A two-second
launch delay lets the parent's deadline precede the child's alarm. This
fixture expects a kill attempt, a five-second wait budget and `SIGKILL`.
The single CPU-bound child must reach `SIGKILL` near 10 CPU seconds without
a parent kill. A 256 MiB anonymous mapping under `RLIMIT_AS` must fail with
`ENOMEM` (fixture exit 72, no pages touched). The fifth case collects a
clean exit first so the owner's `waitpid` gets `ECHILD`.

Each case requires both claims, no terminal in either directory and a free
lock after exit. Fresh inspection, replay and successor commands must
refuse without changing the fixture.
