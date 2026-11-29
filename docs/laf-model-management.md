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

<!-- Modified 2026-11-22: document the isolated client wheel as an alternative to the module entry point. -->

<!-- Modified 2026-11-23: separate local model records from catalog and Router observations. -->
<!-- Modified 2026-11-24: list verified metadata for reviewed Ollama tag mappings. -->
<!-- Modified 2026-11-25: document the separately observed loaded manifest digest. -->
<!-- Modified 2026-11-25: distinguish installed selection from optional registry tracking. -->
<!-- Modified 2026-11-28: document standalone GGUF file registration in place. -->
<!-- Modified 2026-11-28: document the separate reviewed manifest view. -->
<!-- Modified 2026-11-29: record the reviewed SmolLM2 CPU candidate evidence. -->

# LAF model management: offline-tested first slice

## Model setup from the Local AI Fabric plugin

Open the plugin's model setup workflow and run the owner-side CLI from the
verified LAF source directory on the Linux host. Plugin installation and
updates require no model weights. The setup skill and the Router tools belong
to the same plugin. The remote Router tools do not manage model files.

```sh
python3 -B -m inference.local_platform.cli model discover --publisher HuggingFaceTB
python3 -B -m inference.local_platform.cli model discover --publisher Qwen --limit 15
python3 -B -m inference.local_platform.cli model artifacts
python3 -B -m inference.local_platform.cli model reviewed-artifacts
python3 -B -m inference.local_platform.cli model artifact HuggingFaceTB/SmolLM2-135M-Instruct
```

Discovery uses bounded anonymous GETs to the supported Hugging Face publisher
catalogs, sorted by the publisher's most recently updated model records.
Use `--search` to find a named family. Results include the public model name,
card URL, update time and Hub revision. The separate artifact lookup verifies
the public metadata for a reviewed Ollama tag mapping, including license, size
and the full SHA-256 of the manifest returned now. The Hub revision identifies
the public model card; it does not identify the Ollama artifact. The tag is
mutable, and LAF has not pinned a historically reviewed manifest for it.

Choose an Ollama process with an explicit numeric-loopback address and a
persistent model store. Verify that its actual `OLLAMA_MODELS` or container
mount points to that store. Put the new private configuration in an existing
0700 owner directory. Select the exact 0600 `generation.lock` for the same
Router. For a fresh dedicated Router, the owner may create this new lock once
in its private runtime directory before starting the service. Existing
deployments must use their actual lock. Owner setup never starts an engine.

```sh
python3 -B -m inference.local_platform.cli model --config "$PRIVATE/model.json" setup \
  --engine-url "$ENGINE_URL" --generation-lock "$GENERATION_LOCK"
python3 -B -m inference.local_platform.cli model --config "$PRIVATE/model.json" download \
  HuggingFaceTB/SmolLM2-135M-Instruct --digest "$SELECTED_MANIFEST_SHA256"
```

The default model store is `~/.local/share/laf/models`. Pass `--model-store`
with another protected absolute directory, including an existing private
Ollama store. The separate registry defaults to `~/.local/state/laf-models`;
use `--state-dir` for an independent engine or test. Keep both outside the
plugin installation. Setup refuses to replace a configuration file. Complete
any upstream login or license acceptance directly with the provider before
obtaining artifacts that require it.

The explicit download command rechecks the selected digest and delegates to
the existing locked and journaled installer. A mutable tag can still change
between the recheck and Ollama's name-based pull. The final digest check fences
any mismatch and preserves the uncertain operation. The CLI does not register
it as installed or retry it. Use an independent store or a different verified
tag when adopting a new artifact without replacing existing data.

For an existing Ollama store, point the operator's engine and model setup at
that store. Read the identities and select a specific installed model:

```sh
python3 -B -m inference.local_platform.cli model --config "$PRIVATE/model.json" inventory
python3 -B -m inference.local_platform.cli model --config "$PRIVATE/model.json" use-installed \
  --reference "$EXACT_TAG" --digest "$INSTALLED_MANIFEST_SHA256" --profile "$ROUTER_MODEL_ID"
```

`use-installed` checks the exact engine tag and full manifest digest and
returns the identity to use in Router configuration. It does not change that
configuration, create a registry record, or grant deletion rights. To also
track the asset in LAF, see [Catalog, local registry, and Router views](#catalog-local-registry-and-router-views)
for `register-existing`. This optional step verifies the tag and digest in
place without downloading, moving, or deleting model weights.

For an individually downloaded owner-controlled GGUF, first verify its file
SHA-256 and prepare a new Modelfile:

```sh
python3 -B -m inference.local_platform.cli model use-file "$EXISTING_GGUF" \
  --digest "$WEIGHTS_FILE_SHA256" --modelfile "$PRIVATE/Modelfile"
```

The file verification is a read of the chosen original. Use the official
[Ollama import procedure](https://docs.ollama.com/import) to import from
that Modelfile into the intended local engine, with the Router offline, its
generation lock held, no models loaded, and a fresh destination tag. Then use
`inventory` and `use-installed` to select the actual engine manifest. Verify
the GGUF compatibility and any needed template before using it for inference.
The setup path covers the reviewed Ollama mappings and local GGUF preparation.
Strata artifacts still require their own reviewed format and provenance.

Finally, use the installed identity to configure
[the owner's Router profile](laf-configured-models.md) and
`configure-router` allowlist. This is when the installed model becomes a Router
candidate. The owner supplies measured runtime options and verifies readiness
through the same plugin after startup.

## Busy-reader summary

This increment adds catalog, install, list, remove and storage status to the
existing stdlib CLI. It does not replace the Router or load a model. The bundled
catalog preserves `flash`, `coder-next` and `gpt-oss-120b`, but deliberately leaves
unverified provenance, versions, capacity and hashes empty. Those entries cannot
be installed until a user supplies verified metadata.

Run these safe, local checks from the repository root:

```sh
python3 -B -m inference.local_platform.cli model catalog
python3 -B -m inference.local_platform.cli model list
python3 -B -m inference.local_platform.cli model status
python3 -B -m unittest -v inference.local_platform.test_models
python3 -B scripts/check-laf.py --suite portable
```

The examples use the module entry point from the checkout. After the
[isolated wheel installation](client-install.md#offline-wheel-and-isolated-install),
run the same model commands through `laf` in the activated virtual environment
or through that environment's `bin/laf` path. For example, run `laf model catalog`.
The wheel installs the Python client only. Engine provisioning and complete
Docker Compose installation remain separate work.
The existing `status` command still queries the private Router and now includes
an independent local `model_storage` summary. Use `LAF_MODEL_STATE_DIR` to select
the same registry used by model operations; otherwise it reads
`~/.local/state/laf-models`. Catalog, list and local model status do not create directories or contact
Ollama. The opt-in inspect command makes GET-only requests to configured Ollama. Registry entries describe the last verified installation, not a fresh
engine inventory. `loaded_state: not_queried` must not be read as "unloaded."

## Catalog, local registry, and Router views

- `laf model discover --publisher Qwen` lists upstream publisher metadata,
  not supported downloads. `laf model artifacts` checks the reviewed Ollama
  mappings and lists only those that pass their public model card and registry
  manifest checks. Use `laf model artifact PUBLISHER/MODEL` to check just one.
  Each result includes source, engine, license, manifest and model-layer
  digests, model-layer bytes, and total manifest-plus-unique-blob bytes.
  `metadata_verified` refers to the current public metadata, not prior review
  of those exact bytes. `artifact_identity` explicitly reports a current tag
  response and no historically reviewed manifest digest. Format and quantization
  come from the reviewed tag mapping, not from inspecting model weights.
  Pin the displayed manifest digest when choosing to download; the download
  command rechecks it. A `partial` or `unavailable` catalog reports failed
  mappings separately, never as downloads. This view does not download weights,
  read local inventory, or validate Router support.
- `laf model reviewed-artifacts` is the separate LAF-reviewed catalog. It
  lists only reviewed records whose full manifest SHA-256 still matches the
  bytes returned by the public tag, with the recorded metadata and review
  link. A changed tag or unavailable metadata is reported separately, not
  as an offer or as a verified match. The only initial entry is the
  [SmolLM2 CPU candidate](#smollm2-135m-cpu-candidate); listing it changes no
  default or installed model. An empty catalog makes no requests. Even a match proves neither
  retrieval by digest nor availability after the metadata check: Ollama
  still pulls by tag, and the explicit download verifies the final digest.
  This catalog does not change the existing owner-selected exact-digest
  download workflow. It never queries installed, selectable, or loaded
  state.
- `laf model --catalog /PRIVATE/owner-catalog.json installable` shows
  metadata eligibility in the owner's Ollama catalog only. It excludes
  incomplete entries and those requiring separate user setup, including the
  built-in placeholders. It does not verify an upstream artifact's exact
  quantization, size, runtime, or availability. Catalog `required_bytes` is
  a capacity estimate, not an artifact size. This view does not prove local
  installation, compatibility, or that an install will pass preflight.
- `laf model registry` lists recorded owner-local identities without contacting
  the engine or Router. Choose the default LAF state directory or pass an
  owner-managed configuration outside plugin storage with `--config`. Each
  record is a separate versioned JSON file in a protected, immutable snapshot.
  Imported records do not grant deletion rights. Use `laf model --config
  /PRIVATE/model.json inventory` for a current engine observation.
- `laf models` and `laf status` still query the selected Router; registry
  records do not make a model selectable, loaded, or ready. The registry
  explicitly reports all unobserved live states as `not_queried`.

To register an existing Ollama asset by its exact tag and full manifest digest,
or copy verified identities from the legacy journal into the new view:

```sh
laf model --config /PRIVATE/model.json register-existing MODEL_ID \
  --reference EXACT_TAG --digest 'sha256:FULL_MANIFEST_DIGEST'
laf model --config /PRIVATE/model.json migrate-registry
laf model --config /PRIVATE/model.json registry
```

The two record operations require the existing generation lock, refuse an
uncertain journal and query the configured engine's read-only inventory.
Migration verifies the current managed identities against the engine, then
refreshes just the managed entries. Missing or changed engine identities and
conflicts with imported identities leave the previous snapshot intact. An
unchanged snapshot is not republished. Migration leaves `models.json`,
including its deletion authority and operation history, intact.

Run migration when the managed inventory changes. Imported records are
historical observations, not proof an asset still exists. New managed
installs cannot claim an imported model's ID or exact engine reference, even
if the engine no longer has that asset. Existing managed deletion rights are
unchanged. A single atomic
pointer publishes the whole snapshot. After an interruption, use `laf model
registry` to inspect which complete snapshot is active. Unpublished and older
snapshots are not read as current state and are not automatically pruned in
this version. Neither operation downloads, moves or removes model bytes.
Register a standalone GGUF directly if you want to track it without copying it
into Ollama or assigning it to any engine:

```sh
laf model --config /PRIVATE/model.json register-file MODEL_ID "$EXISTING_GGUF" \
  --digest "$WEIGHTS_FILE_SHA256"
laf model --config /PRIVATE/model.json registry
```

Without `--config`, these commands use the default registry or
`LAF_MODEL_STATE_DIR`, with an existing owner directory as its parent.
Use the absolute path to a protected owner-controlled file, under the default
model store or another directory outside plugin storage and registry state.
Registration checks the supported GGUF header and the entire file SHA-256;
it does not validate the model's tensors, license, quantization, or runtime
compatibility. The private record stores the exact path, digest, size, and
`ownership: imported`; `engine: null` means no engine was assigned. It
does not contact Ollama or take the Router generation lock. Repeating the
same registration verifies the bytes again and preserves the existing record;
if the file is missing or changed, the previous record remains historical.
No Modelfile is created and the source bytes are neither moved nor deleted.
The separate `file-registry` snapshot leaves `registry` and `models.json`
readable as before in older releases; only newer releases list the file
records. Use the newer client for writes once you register files. Older
clients do not know those IDs and can reuse one for an Ollama model. The
newer registry reports such conflicts as `conflicting_file_ids` without
listing the conflicting file as an ordinary record or changing its bytes.
Use `use-file` only if you also want to prepare an Ollama import. Registry to
Router binding is separate work.

## What is implemented

- Strict, bounded catalog metadata: ID, engine, exact tagged reference, source,
  license and license URL, version, capacity estimate, engine manifest SHA-256,
  and a user license/authentication setup requirement.
- Ollama's existing management APIs: `GET /api/tags`, `GET /api/ps`,
  `POST /api/pull` with streaming disabled and `DELETE /api/delete`.
  Bare hexadecimal wire digests are normalized to `sha256:<hex>` in the registry.
- Separate persistent private JSON registry, bounded operation history, atomic
  replacement and fsync. Directory creation is also synced before a mutation.
- Nonblocking operation lock and the existing Router lifetime generation lock.
  An active Router or any loaded model blocks install/remove. Nothing is stopped,
  unloaded, restarted or migrated to make management work.
- Durable write-ahead pending journal. An uncertain engine outcome or digest
  mismatch leaves the pending operation in place and blocks later mutations.
  No pull/delete retry or automatic cleanup is attempted.
- Removal only of models previously installed by this registry, with the same
  engine scope and digest and no loaded models. A matching preexisting unmanaged
  model is refused rather than adopted or later deleted.
- Registry binding to numeric-loopback engine identity, model-store path and
  generation-lock path. Changing that scope does not confer deletion rights on
  another engine. Endpoint identity is not a cryptographic server identity.
- No Docker socket, Docker commands, new listener, credentials, shell commands,
  inference calls or license acceptance in this module.

All three compatibility profile IDs remain available in the Router. This module
only implements an Ollama mutation adapter. Strata/Flash installation remains
blocked until its artifact format and provenance contract are verified. The
existing Flash residency, large-model exclusion and physical resource-release
barriers are unchanged.

## Operator-supplied inputs for a future live acceptance

Do not copy the following placeholders into a production config and claim setup
is complete. No live install/remove was performed for this increment.

Both catalog and configuration must be regular owner-only files (`0600`) inside
an owner-only directory (`0700`), with no symlink or hardlink aliases. The selected
model-store directory must already exist and be owner-only. The state directory's
parent must already exist; the state directory can be created privately on first
mutation. The generation lock must already be the exact existing Router lock;
this code never creates it or changes its mode.

A configuration has exactly these fields:

```json
{
  "state_dir": "/OWNER_CONTROLLED_PERSISTENT_STATE/laf-models",
  "model_store": "/EXISTING_PERSISTENT_OLLAMA_STORE",
  "generation_lock": "/EXISTING_ROUTER_RUNTIME/generation.lock",
  "engine_url": "http://127.0.0.1:11434"
}
```

Only explicit numeric loopback HTTP endpoints and ports are accepted. There is
no proxy, redirect following, DNS hostname, remote transport or default engine
endpoint. The code does not discover the current host Docker container address
or start an engine. This protects existing service boundaries; it also means the
current Router-owned internal Docker endpoint is not automatically usable here.
An independently reviewed managed-engine/container control boundary is still
needed for that integration.

The operator must verify that the selected Ollama server's actual `OLLAMA_MODELS`
store is backed by the named persistent storage, and that registry state is also
on persistent storage. `model_store` is used for a free-space preflight; an HTTP
client cannot prove the server's filesystem mapping. This increment does not
claim verified model-volume persistence or clean-host/container acceptance.
The capacity number is a preflight estimate, not a hard engine download quota.

A private catalog is a JSON array. Each entry has exactly these keys:

```json
{
  "id": "USER_CHOSEN_PROFILE",
  "engine": "ollama",
  "reference": "OWNER/MODEL:EXACT_TAG",
  "source": "https://OFFICIAL_MODEL_SOURCE",
  "license": "VERIFIED_LICENSE_IDENTIFIER",
  "license_url": "https://OFFICIAL_MODEL_LICENSE",
  "version": "VERIFIED_VERSION",
  "required_bytes": 1,
  "digest": "sha256:REPLACE_WITH_64_VERIFIED_LOWERCASE_HEX_DIGITS",
  "user_setup_required": true
}
```

The placeholders are intentionally invalid and the size is not a model estimate.
Do not invent a digest, license or capacity from the model's marketing name.
`digest` is the Ollama manifest digest, not necessarily the SHA-256 of one weight
file. Distinct IDs cannot alias the same engine reference. Explicit Ollama tags
are required; the expected digest detects content changes behind a mutable tag.

If explicit license acceptance or authentication is necessary, the user must
complete it directly through the provider's official interface. LAF does not
perform or bypass it. `user_setup_required: true` always blocks install. A catalog
entry with `false` is an operator declaration that required user steps are
complete or not required; it is not legal verification by this code.

Only after those inputs and the storage mapping are verified, and no service or
user workload holds the existing generation lock, the relevant command shapes
are:

```sh
python3 -B -m inference.local_platform.cli model --catalog /PRIVATE/catalog.json --config /PRIVATE/config.json install MODEL_ID
python3 -B -m inference.local_platform.cli model --config /PRIVATE/config.json list
python3 -B -m inference.local_platform.cli model --config /PRIVATE/config.json status
python3 -B -m inference.local_platform.cli model --config /PRIVATE/config.json remove MODEL_ID
```

Remove is destructive to the named managed engine model. It never deletes the
source catalog or directly traverses/removes model files. Do not run these live
mutation examples against existing user models merely to test the code.

If an operation reports uncertainty, first inspect engine inventory and the
private pending journal without retrying the mutation. Recovery/reconciliation
needs an explicit follow-up implementation or a carefully reviewed operator
procedure. Deleting the journal to force a replay is not a supported recovery
method.

## Verification and remaining acceptance

The model tests use fake engines, temporary directories, synthetic metadata and
the documented Ollama API response shapes. They cover ownership, stale registry
records, manifest digest normalization, active generation locks, uncertainty,
capacity and operator-supplied metadata requirements. Run the explicit portable
suite above for this standalone tree; it lists all socket-only tests as unexecuted.
Socket-capable executors can run `python3 -B scripts/check-laf.py --suite full`.

API shape references:

- <https://docs.ollama.com/api/tags>
- <https://docs.ollama.com/api/ps>
- <https://docs.ollama.com/api/pull>
- <https://docs.ollama.com/api/delete>

Live engine lifecycle, persistent-volume replacement, crash recovery, Strata
artifact management, clean-host installation and physical second-PC acceptance
remain separate work. Unit/mocked success does not complete those gates.

## V2: non-mutating engine inspection

V2 adds a GET-only observation path, using the same explicit private configuration:

```sh
python3 -B -m inference.local_platform.cli model --catalog /PRIVATE/catalog.json --config /PRIVATE/config.json inspect MODEL_ID
```

This requests only `/api/tags` and `/api/ps`. It does not create registry state,
acquire the generation lock, download, delete, load, unload, generate, log in or
accept legal terms. It can observe an engine while the Router's generation lock
is held. A CLI-level mock test verifies exactly the two GETs while that lock is
held, and verifies that no state directory is created.

`installed` and `loaded` describe the returned engine inventories for the exact
catalog reference. `engine_manifest_digest` comes from `/api/tags`, and
`digest_matches` compares it with the catalog's expected manifest digest. That
comparison is null if either input is unavailable. Separately,
`loaded_manifest_digest` is the digest reported by `/api/ps` for the exact
catalog reference, normalized to `sha256:...`, or null if a successful running
inventory contains no matching reference. It may identify a different manifest
level than the catalog entry and is not compared with the catalog or installed
digest. A failed, malformed or ambiguous inventory produces no partial result.
`registry_record_matches` compares saved metadata with the exact catalog model
ID, reference, and digest in the configured engine scope. `registry_ownership`
reports `imported`, `managed`, or null when no saved identity matches. An import
can still match saved metadata after the engine asset disappears or changes.
Only a matching managed journal record with the same currently installed
digest sets `managed` to true. This inspection does not adopt an import or
grant deletion authority.

An inventory result does not establish model compatibility, current weight-file
hashes or the actual engine store's volume mapping. The output explicitly labels
those checks as not evaluated, not recomputed and not verified. The two GETs are
separate observations, not an atomic engine snapshot; other authorized clients
can change engine state between them.

## Evidence and installable metadata

Historical private model inventories and host acceptance reports are not included
in this standalone source draft. The regression fixture at
[`provenance-synthetic.json`](../inference/local_platform/fixtures/provenance-synthetic.json)
is explicitly synthetic. It grants no rights and describes no acquired asset.
Tests verify that it cannot be used as an installable catalog and that the built-in
catalog still leaves every unverified provenance field empty. All built-in installs
remain blocked before contacting an engine.

An experiment report hash, runtime image digest, executable hash, model weight
hash and engine manifest digest identify different objects. Do not substitute one
for another, or transfer evidence across similarly named quantizations.

A complete installable entry still needs evidence for the exact chosen artifact,
its license and user-required steps, per-file identity/size, engine manifest,
compatible packaging and persistent store/capacity. No complete built-in entry or
new runtime-compatibility result is supplied by this source draft.

## SmolLM2 135M CPU candidate

This is an owner-selected CPU candidate, not a default or a claim about coding
quality, tool calling, Codex dispatch, or GPU/NPU support.

- Upstream: [HuggingFaceTB/SmolLM2-135M-Instruct](https://huggingface.co/HuggingFaceTB/SmolLM2-135M-Instruct/tree/12fd25f77366fa6b3b4b768ec3050bf629380bac), public and ungated, with Apache-2.0 card metadata at that revision.
- Conversion: [QuantFactory upload](https://huggingface.co/QuantFactory/SmolLM2-135M-Instruct-GGUF/commit/a6b7826ed969c3926a98359e39912af137b464cb). The published Git LFS pointer matches the Ollama model layer digest and size below. The exact converter build, input revision and registry acquisition route are not established.
- Package: [`smollm2:135m-instruct-q4_K_M`](https://ollama.com/library/smollm2:135m-instruct-q4_K_M). Raw manifest: 1,001 bytes, `sha256:fd316850965252d917ac2bf811adef10ba91e129e5f2809f2a24a8501ff73e4f`. Manifest and unique blobs total 105,467,868 bytes.
- Published tag metadata was retrieved independently twice and matched byte-for-byte. The evidence review found no blocking discrepancy but did not itself retrieve the raw endpoint or rerun the smoke test.
- Offline CPU smoke: Ollama 0.40.15 recognized the exact manifest, and its effective template, system and stop settings matched. One synthetic non-stream chat returned HTTP 200 and completed at its 16-token cap. No model is shipped with LAF. The tag remains mutable; digest-addressed retrieval was not verified.

| Descriptor | Bytes | Digest |
| --- | ---: | --- |
| v1+json | 564 | `sha256:1fea59ae7deda3b061211ff5683d4d16c2fd69730e4b1860c7911e3faef6a05f` |
| model | 105,454,144 | `sha256:8030f04528538d47bda434f6f0bdf3952c40a58123e4d5e755332f23731a8684` |
| system | 68 | `sha256:fbacade46b4da804e0398c339c64b944d4b954452adf77cf050b49420116129e` |
| template | 675 | `sha256:d502d55c1d609104ae6127aee92eb940e51e15c56dfb26dbd067e2771ee746f1` |
| license | 11,357 | `sha256:58d1e17ffe5109a7ae296caafcadfdbe6a7d176f0bc4ab01e12a689b0499d8bd` |
| params | 59 | `sha256:f02dd72bb2423204352eabc5637b44d79d17f109fdb510a7c51455892aa2d216` |

To reproduce the manifest identity check without fetching weights:

```sh
set -eu
manifest=$(mktemp)
trap 'rm -f -- "$manifest"' EXIT
curl --proto '=https' --max-time 12 --max-filesize 8192 -fsS \
  -o "$manifest" 'https://registry.ollama.ai/v2/library/smollm2/manifests/135m-instruct-q4_K_M'
printf '%s  %s\n' \
  fd316850965252d917ac2bf811adef10ba91e129e5f2809f2a24a8501ff73e4f "$manifest" | sha256sum -c -
```

A mismatched response is not the reviewed artifact. The check does not install
anything or establish current Router availability.
