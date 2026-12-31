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

<!-- Modified 2026-11-22: identify the third-party client and distinguish source-preview and component versions. -->
<!-- Modified 2026-12-31: record the 2026-12-30 offline SDK and native discovery checks separately from earlier runs. -->

# Install the experimental LAF plugin in Codex

[Codex](https://openai.com/codex/) is an OpenAI product used as a client.
The LAF plugin is independently developed by I-plusplus Inc.; the integration
does not imply affiliation or endorsement.

The [LAF 0.0.1 tag](https://github.com/i-pp/laf/tree/0.0.1) is an experimental
source preview, not a self-provisioning inference stack. The plugin manifests
and integrated MCP server report the component version `0.1.0`, which is
separate from the source-preview tag.
The fully opted-in catalog contains 29 tools, including the read-only
`codex_models_list` and five owner-scoped Router tools.
First satisfy the [existing owner-host prerequisites](integrated-plugin-install.md):
SDK 1.30.0, daemon/policy/grant state, an owner-only
Router and private receipt directory. Do not copy another person's credentials
or runtime. Local Core/Router needs no OpenAI account; optional Codex operations
use that operator's separately authorized installation.

On a fresh host, start with the install-only check below. It does not need
a Codex sign-in or an inference backend.

## Verify a fresh online install

**Pass condition:** in a new private workspace, install the reviewed MCP SDK,
load it from its isolated Python, and get `status: prepared` from the installed
LAF runtime's `doctor` command. Keep backend settings unconfigured. This is the
install-only check, not a complete production setup.

1. On Linux x86-64, use an existing CPython 3.12 or 3.14 with `venv` and pip
   22.3 or newer. Allow official dependency acquisition only for the SDK
   preparation step. From the root of the exact reviewed source checkout,
   build a source-only ZIP into a new private workspace:

   Use the following from the root of that reviewed checkout; the path check
   reuses its bootstrap directory validator before creating a workspace.

   ```sh
   REVIEWED_ROOT="$(pwd -P)"
   VERIFY_PARENT="${XDG_DATA_HOME:-$HOME/.local/share}/laf/verification"

   verify_laf_directory() {
     python3 -I -B - "$REVIEWED_ROOT" "$1" "$2" <<'PY'
   import os
   from pathlib import Path
   import runpy
   import stat
   import sys

   root, value, mode = sys.argv[1:]
   path = Path(value)
   if not path.is_absolute() or str(path) != value or ".." in path.parts:
       raise SystemExit("Expected a canonical absolute verification path")
   bootstrap = runpy.run_path(str(Path(root) / "runtime/integration/laf_bootstrap.py"))
   protect = bootstrap["protected_directory"]

   try:
       if mode == "create":
           for directory in reversed((path, *path.parents)):
               if directory == directory.parent:
                   continue
               try:
                   directory.lstat()
               except FileNotFoundError:
                   parent_fd = protect(directory.parent)
                   try:
                       os.mkdir(directory.name, 0o700, dir_fd=parent_fd)
                   finally:
                       os.close(parent_fd)
               os.close(protect(directory))
       fd = protect(path)
       try:
           info = os.fstat(fd)
           if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
               raise ValueError("Expected an owner-only directory")
       finally:
           os.close(fd)
   except (OSError, ValueError):
       raise SystemExit("Verification directory or an ancestor is not protected") from None
   PY
   }

   laf_archive_hash() {
     HASH_LINE="$(sha256sum < "$1")" || return 1
     HASH_VALUE="${HASH_LINE%% *}"
     case "$HASH_VALUE" in ''|*[!0-9a-f]*) return 1 ;; esac
     [ "${#HASH_VALUE}" -eq 64 ] && printf '%s\n' "$HASH_VALUE"
   }

   unset WORK BUILD_ARCHIVE ARCHIVE ARCHIVE_SHA256
   if verify_laf_directory "$VERIFY_PARENT" create &&
      WORK="$(mktemp -d -- "$VERIFY_PARENT/run.XXXXXXXX")" &&
      verify_laf_directory "$WORK" check; then
     BUILD_ARCHIVE="$WORK/laf-0.1.0-source.zip"
     if python3 -I -B "$REVIEWED_ROOT/scripts/check_release_names.py" --checkout "$REVIEWED_ROOT" &&
        python3 -B "$REVIEWED_ROOT/scripts/build-integrated-source.py" --output "$BUILD_ARCHIVE" &&
        python3 -I -B "$REVIEWED_ROOT/scripts/check_release_names.py" "$BUILD_ARCHIVE" &&
        ARCHIVE_SHA256="$(laf_archive_hash "$BUILD_ARCHIVE")"; then
       ARCHIVE="$BUILD_ARCHIVE"
       printf 'Verified source ZIP: %s  %s\n' "$ARCHIVE_SHA256" "$ARCHIVE"
     else
       unset ARCHIVE ARCHIVE_SHA256
       printf 'Source ZIP build or verification failed. Stop here.\n' >&2
       false
     fi
   else
     unset WORK ARCHIVE ARCHIVE_SHA256
     printf 'Cannot create a private verification workspace under %s. Stop here.\n' "$VERIFY_PARENT" >&2
     false
   fi
   ```

   Each run gets a separate owner-only folder under the LAF data directory,
   not a temporary system path or global LAF or Codex configuration. Do not
   change permissions on shared folders to make the check pass. Keep the
   source identity and printed archive digest with the check record. The
   filename and component version do not establish that an archive was released.

2. Extract only the checked archive into a new directory. Inspect the Python
   environment, then prepare a reviewed dependency bundle from that source:

   ```sh
   if [ -n "${WORK:-}" ] && [ -n "${ARCHIVE:-}" ] && [ -n "${ARCHIVE_SHA256:-}" ] &&
      verify_laf_directory "$WORK" check &&
      [ "$(laf_archive_hash "$ARCHIVE")" = "$ARCHIVE_SHA256" ]; then
     mkdir -m 700 -- "$WORK/source" &&
       python3 -m zipfile -e "$ARCHIVE" "$WORK/source" &&
       cd "$WORK/source" &&
       python3 -I -B scripts/laf-sdk.py inspect --bundle "$WORK/sdk-bundle" --prefix "$WORK/sdk"
   else
     unset ARCHIVE ARCHIVE_SHA256
     printf 'No verified source ZIP for this workspace. Stop here.\n' >&2
     false
   fi
   ```

   Only if inspection reports `ready_for_explicit_action` with no preflight
   issues, acquire the official metadata and wheels:

   ```sh
   python3 -I -B scripts/laf-sdk.py prepare --bundle "$WORK/sdk-bundle" --prefix "$WORK/sdk"
   ```

   Review the emitted `review.json` and use that exact review's
   `install_dry_run_command`, then `install_command`. The install uses only the
   reviewed local wheels; the overall fresh-install check remains online.
   Do not bypass a refusal or reuse another bundle's review hash. A previously
   verified SDK can be reused by explicit reference for runtime preparation, but
   that does not count as a fresh SDK installation. See the
   [SDK guide](laf-sdk-install.md) for the lock and dependency checks.

3. Confirm the actual installed SDK, then dry-run, prepare and check the new
   runtime. Do not activate or reconfigure an existing client for this check.

   ```sh
   SDK_PYTHON="${WORK:?Create the verification workspace first}/sdk/venv/bin/python"
   PREFIX="$WORK/laf-runtime"
   BOOT=runtime/integration/laf_bootstrap.py

   "$SDK_PYTHON" -I -B -c 'from importlib.metadata import version; import mcp; print(version("mcp"))' &&
     python3 -B "$BOOT" prepare --prefix "$PREFIX" --sdk-python "$SDK_PYTHON" --dry-run
   ```

   Only after reviewing those results, prepare the new prefix and run the
   copied `doctor` command:

   ```sh
   python3 -B "$BOOT" prepare --prefix "$PREFIX" --sdk-python "$SDK_PYTHON" &&
     python3 -B "$PREFIX/runtime/integration/laf_bootstrap.py" doctor --prefix "$PREFIX"
   ```

   Record the SDK install receipt, import/version and `doctor` results. For this
   source, the reviewed SDK is MCP 1.30.0. Require `prepared` with the expected
   unconfigured backends and no started services. Treat `execution_ready: false`
   as expected here. `doctor` reports interpreter metadata; it does not replace
   the actual SDK import or prove that a backend will start.

**Evidence scope:** an earlier development candidate (`0d604e75`) passed the
fresh Ubuntu 26.04.1 online install and a separate local SDK stdio check
(29 exact schemas and unconfigured backends refused without dispatch). That
same earlier candidate also passed a separate native Codex 0.173.0 loader check
with one plugin, one server and 29 schemas. A later candidate (`01cb4050`) passed
reviewed SDK installation and runtime preparation into another new prefix on
the test host; the earlier native loader check is not evidence for that later
ZIP. These are versioned observations, not a support range.

The reviewed MCP SDK version and wheel hashes are reproducibility requirements
for this installation; the integrated frontend in this checkout still requires
SDK 1.30.0 at startup. The Codex client and its app-server are separate:
the installed client must provide the required loader/registration features,
and the pipeline checks the requested operation's capabilities rather than
a Codex version allowlist. Record the actual native version and check discovery
separately before claiming support on a candidate. If testing an installed
client, the [isolated runner's inspect step](installed-acceptance.md#isolated-installed-runner)
checks the actual SDK and catalog without generation; native loader evidence is
separate. This install-only checklist does not
establish real account/provider execution, Router readiness, an external
ChatGPT connection, or release completion. For explicit backend configuration,
see [new private runtime setup](bootstrap.md).

## Existing owner host: simplest supported path

Review the checkout, create your private `~/.config/laf/plugin.json` as described
in the prerequisite guide, then use an absolute checkout path:

```sh
python3 -B /absolute/path/to/laf/launcher.py --check
codex mcp add laf -- python3 -B /absolute/path/to/laf/launcher.py
codex mcp list
```

These are operator-run commands. `--check` validates metadata only; it does not
accept the SDK, daemon, authentication or models. `mcp add` changes Codex's local
MCP configuration. First check `codex mcp list` and do not overwrite an existing
server named `laf`. No extra API listener or cloud binding is needed. Reopen the
Codex session after registration and verify discovery of 29 tools and harmless
status reads before attempting actions. Do not run a model merely as discovery.

## Codex local marketplace option

The checkout also includes portable `plugin.json`/`mcp.json`, a matching
`.codex-plugin/plugin.json` compatibility overlay, Codex `.mcp.json`, and
`.agents/plugins/marketplace.json`. The commands below were observed with
Codex CLI 0.167.0; confirm the corresponding marketplace and plugin commands
in your installed client's help output. The observed version is not a minimum
or a guarantee for other releases.

Use a source-only ZIP built by `scripts/build-integrated-source.py`, extracted
under a new private directory, rather than registering a Git checkout. The
Codex installer copies the source directory, including a checkout's `.git`
metadata if present. The source builder excludes all Git/runtime evidence.

```sh
python3 -B /absolute/path/to/laf/scripts/build-integrated-source.py --output /absolute/new/laf-0.1.0-source.zip
(umask 077; mkdir /absolute/new/laf-0.1.0 && python3 -m zipfile -e /absolute/new/laf-0.1.0-source.zip /absolute/new/laf-0.1.0)
codex plugin marketplace add /absolute/new/laf-0.1.0
codex plugin add laf@laf-experimental
```

All example destinations must be new; preserve existing directories and records.
Choose this OR direct MCP registration, not both, to avoid duplicate tools.
The marketplace is local source and has no account/app binding. Installation
copies source into Codex's plugin cache; it neither provisions the daemon nor
installs SDKs/models. Never edit the cache as the development source.
Both discovery checks below used the actual Codex loader and MCP SDK.
Installation and discovery alone do not establish that the advertised
tools' backend actions work.

See [provider catalog and reasoning-effort selection](codex-model-selection.md)
for the added read-only tool and immutable input settings.

## Native discovery on 2026-12-30

A clean, disposable VM ran offline with Codex 0.180.0 from the
signature-verified official Linux x86_64 distribution and MCP SDK 1.30.0.
The LAF install archive `laf-0.1.0-source.zip` for commit
`caafdf1fa24ce0bb7e1ddb146d362b2fb906986f` contained 460 members and had
SHA-256 `274ed596a25467e83c23ddd32d515cd80c78a115c44b36eee6cb2a6365dc47c2`.
This is the digest of that LAF-built archive, not a GitHub-generated
source-code ZIP or tarball. It predates and excludes the present
documentation edits.

The check ran `prepare --dry-run`, then `prepare` and the installed `doctor`.
All 460 files in the plugin cache and all source files copied into the
prepared runtime matched their archive counterparts byte for byte.

- **MCP SDK over stdio.** The `initialize` response reported
  `serverInfo.version` `0.1.0` and `protocolVersion` `2025-11-25`.
  The client called `list_tools()` (`tools/list`). All 29 tools matched
  the expected names, descriptions, `inputSchema` and `annotations` exactly.
  The terminal `nextCursor` was `null`.
- **Native Codex loader.** The only outer RPCs were `initialize`,
  `initialized`, `plugin/installed` and an unfiltered `mcpServerStatus/list`.
  The local marketplace showed `laf@laf-experimental` enabled at version
  `0.1.0`. All 29 names, `inputSchema` values and `annotations` matched
  exactly. Each description differed only by the same known attribution
  suffix added by Codex. The response had `toolsError: null` and no next
  cursor.

The two checks made zero tool calls. Codex warned that it did not create
helper aliases because `CODEX_HOME` was under the harness's `TMPDIR`.
System Bubblewrap was absent from the guest's `PATH`. Codex reported using
its bundled Bubblewrap. Workspace and helper execution remain unverified.

The run used no account or login and involved no inference, Router or
provider. It did not exercise managed installation or updates. Release
acceptance remains open.

## Completed local loader and discovery evidence

This historical acceptance belongs to source commit
[`b531d31b6db9206a5a5c15ba2efb7d406931fc64`](https://github.com/y-ooya-ipp/laf/commit/b531d31b6db9206a5a5c15ba2efb7d406931fc64).
Its source-only ZIP contained 363 members, with SHA-256
`027aa71249d722df9af8af678e64cc6f177a56d0fd624a94e2731229dbc01122`.
Every source/cache file matched byte-for-byte. No later all-source ZIP, including
one containing these documentation edits, is covered by that run. The
[public PR record](https://github.com/i-pp/laf/pull/12) records the evidence;
[source CI for the same commit](https://github.com/i-pp/laf/actions/runs/43419504551)
is separate from loader acceptance.

- Official Codex CLI 0.167.0 used a new isolated HOME/CODEX_HOME and plugin cache,
  synthetic private fake-runtime/UDS fixtures, and an existing SDK 1.30.0.
- From a separate empty working directory, the actual loader resolved the
  relative `.mcp.json` working directory and launcher. SDK-backed MCP discovery
  reported `laf@laf-experimental`, 33 unique tools with the exact expected
  schemas, `serverInfo.version` 0.1.0 and `toolsError` null.
- The only outer RPCs were `initialize`, `initialized`, `plugin/installed` and
  `mcpServerStatus/list`. Fixture contacts, audited tool calls and receipts were
  all zero. All nine tracked processes, including observed descendants, were
  confirmed absent after cleanup; directly owned children were reaped.
- Resource observations were sampled, not continuous measurements or an OS
  sandbox. Independent read-only evidence review passed.

This establishes loader/cache/discovery only, not clean-host setup, all 33 tool
operations, real-account/provider model or reasoning-effort execution, billing,
zero native TCP activity, 8-16 GB VRAM suitability, live backend adoption or
public-directory release. Existing daemon, policy, grants, Router/SDK and
private configuration prerequisites still apply.

A separate [bounded Sol/max application-path trial](codex-model-selection.md#bounded-solmax-application-path-result)
completed through a private carrier, not a normal plugin installation. It does
not extend this historical loader/archive scope or verify provider effort.

## Versions and limits

The source plugin and integrated MCP `serverInfo.version` are 0.1.0. The standalone
Router5 component already has its own 0.1.0 version. JSON Schema URLs containing
1.0.0 are format versions, not LAF releases. An existing remote ChatGPT App's
1.0.0 listing is separate stored connection metadata: changing this checkout or
refreshing tools alone does not establish that the listing has changed.

No npm/uvx wrapper is published here. Those wrappers would not remove the daemon,
policy, auth, model and owner-socket prerequisites. A fresh online install-only
check is separate from provisioning all working backends on another host.
8-16 GB VRAM hardware acceptance and backend execution are not established here.

The commands were checked against the installed CLI's `--help`. Each loader
check covers only its recorded client and archive. These examples are
not an instruction to alter an existing host automatically. No private tool output,
credentials, model output or SDK binary is included in this source package.
