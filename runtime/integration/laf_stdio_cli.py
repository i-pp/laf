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

# Scope: this newly authored file only; imported private source is not relicensed.
"""Private operator stdio entrypoint; no installer, daemon or provider lifecycle.

HTTP keeps its separately reviewed entrypoint/auth policy. Existing Codex/local
helper flags remain opt-in; Router5 has its own explicit owner-only configuration.
"""
# Modified 2026-11-13: explicit NEW-prefix bootstrap/deny-all setup; legacy behavior retained.
# Modified 2026-11-21: enforce the supported SDK interpreter before loading the runtime.
# Modified 2026-12-05: load only the fixed mailbox and bounded Codex binding for the first roundtrip.
import argparse,importlib.metadata,os,sys
from pathlib import Path
from types import SimpleNamespace
SUPPORTED_SDK='1.30.0'
class UsageError(ValueError):pass
class Parser(argparse.ArgumentParser):
 def error(self,message):raise UsageError('Invalid startup options')

def _components():
 from legacy_tool_adapter import runtime_path
 from runtime_scope import resolve_project_root
 from laf_stdio_adapter import StdioRouterAdapter
 from laf_shared_tools import build_router_application,UnconfiguredRouterApplication
 from laf_stdio_lifecycle import run_stdio
 def pipeline(runtime):
  from codex_host import DaemonPipelineProxy
  return DaemonPipelineProxy(runtime)
 return SimpleNamespace(resolve_project_root=resolve_project_root,runtime_path=runtime_path,pipeline=pipeline,router=build_router_application,unconfigured_router=UnconfiguredRouterApplication,adapter=StdioRouterAdapter,serve=run_stdio)

def main(argv=None):
 if sys.version_info<(3,12):
  print('LAF requires Python 3.12 or later.',file=sys.stderr);return 1
 parser=Parser(description='Private LAF composed stdio frontend; does not install or switch services')
 parser.add_argument('--runtime',type=Path,required=True,help='Explicit existing private runtime')
 parser.add_argument('--runtime-project-root',type=Path,help='Explicit owner-controlled original runtime anchor; no guard bypass')
 for flag,help in (
  ('writes','Existing fixed-policy legacy write tools; default off'),
  ('chat-mailbox','Existing non-secret fixed-slot mailbox'),
  ('mailbox-grants','Existing finite mailbox grant; requires mailbox'),
  ('codex-pipeline','Existing daemon Codex pipeline; never start a daemon/account'),
  ('experiments','Existing pinned read-only experiment projection'),
  ('laf-router','Add five owner-scoped Router job tools; submit may start/switch providers')):
  parser.add_argument('--allow-'+flag,action='store_true',help=help)
 parser.add_argument('--laf-router-unconfigured',action='store_true',help='Explicit deny-all Router state; schemas remain visible, no endpoint or receipts are opened')
 parser.add_argument('--laf-bootstrap-bindings',action='store_true',help='Read one explicit anchored bootstrap binding snapshot; no endpoint discovery or fallback')
 parser.add_argument('--first-roundtrip',action='store_true',help='Use the prepared fixed mailbox and staged Codex calls only')
 parser.add_argument('--laf-router-socket',type=Path)
 parser.add_argument('--laf-router-state',type=Path)
 parser.add_argument('--laf-router-model',action='append',default=None,help='Explicit allowed model ID; repeat for multiple IDs; no default or discovery-based enablement')
 try:args=parser.parse_args(argv)
 except UsageError:
  print('Invalid LAF stdio startup options; use --help. No runtime was opened.',file=sys.stderr);return 1
 if args.first_roundtrip and any((
     args.allow_writes, args.allow_chat_mailbox, args.allow_mailbox_grants,
     args.allow_codex_pipeline, args.allow_experiments, args.allow_laf_router,
     args.laf_router_unconfigured, args.laf_bootstrap_bindings,
     args.laf_router_socket, args.laf_router_state, args.laf_router_model)):
  print('Select the first-roundtrip profile on its own. No runtime was opened.',file=sys.stderr);return 1
 if (args.allow_mailbox_grants and not args.allow_chat_mailbox) or (args.allow_laf_router and not (args.laf_router_unconfigured or args.laf_bootstrap_bindings) and (args.laf_router_socket is None or args.laf_router_state is None or not args.laf_router_model)) or ((not args.allow_laf_router or args.laf_router_unconfigured or args.laf_bootstrap_bindings) and any(x is not None for x in (args.laf_router_socket,args.laf_router_state,args.laf_router_model))) or ((args.laf_router_unconfigured or args.laf_bootstrap_bindings) and not args.allow_laf_router) or (args.laf_bootstrap_bindings and args.laf_router_unconfigured):
  print('Incomplete LAF stdio opt-in configuration; use --help. No runtime was opened.',file=sys.stderr);return 1
 try:
  from runtime_scope import require_unmanaged
  require_unmanaged(args.runtime,args.runtime_project_root,args.laf_router_state,args.laf_router_socket)
 except (OSError,ValueError):
  print('LAF stdio runtime unavailable.',file=sys.stderr);return 1
 try:version=importlib.metadata.version('mcp')
 except importlib.metadata.PackageNotFoundError:version=None
 if version!=SUPPORTED_SDK:
  print('MCP SDK1.30.0 runtime required. Use the installed SDK interpreter; no automatic installation is performed.',file=sys.stderr);return 1
 os.umask(0o077)
 try:
  parts=_components();anchor=parts.resolve_project_root(args.runtime_project_root);runtime=parts.runtime_path(args.runtime,project_root=anchor)
  pipeline=parts.pipeline(runtime) if args.allow_codex_pipeline else None
  binding_options={}
  if args.first_roundtrip:
   from backend_state import BACKENDS, SINGLE_ORDINARY_PROFILE, bootstrap_paths, load_state, state_sha256
   _,project=bootstrap_paths(runtime)
   state,raw=load_state(runtime)
   if (project!=anchor or state is None or state['schema']!=2
       or set(BACKENDS)-set(state['unconfigured'])!={'mailbox','codex_pipeline'}
       or (state.get('scheduler') or {}).get('profile')!=SINGLE_ORDINARY_PROFILE):
    raise ValueError('Prepared first-roundtrip bindings required')
   policy=state['codex']['policy']
   if policy['schema']!=1 or policy['max_threads']!=1 or policy['max_tasks']!=1 or len(policy['models'])!=1:
    raise ValueError('A single Codex thread and task must be selected')
   binding_options={'backend_state_sha256':state_sha256(raw),'first_roundtrip':True}
   pipeline=parts.pipeline(runtime)
   app=None
  elif args.laf_bootstrap_bindings:
   from backend_state import load_state,state_sha256,bootstrap_paths
   bootstrap_paths(runtime);state,raw=load_state(runtime)
   if state is None:raise ValueError('Explicit bootstrap binding state required')
   binding_options={'backend_state_sha256':state_sha256(raw)}
   binding=state.get('router')
   if binding is None:
    if 'router' not in state['unconfigured']:raise ValueError('Explicit Router state required')
    app=parts.unconfigured_router()
   else:
    app=parts.router(socket_path=binding['socket'],state_directory=binding['receipts'],models=binding['models'],
       socket_identity=binding['socket_identity'],binding_runtime=runtime,binding_sha256=state_sha256(raw))
  elif args.laf_router_unconfigured:
   from backend_state import load_unconfigured
   if 'router' not in load_unconfigured(runtime):raise ValueError('Explicit runtime Router deny-all state required')
   app=parts.unconfigured_router()
  else:
   if args.allow_laf_router:
    from backend_state import load_unconfigured
    if 'router' in load_unconfigured(runtime):raise ValueError('Router remains explicitly unconfigured')
   app=parts.router(socket_path=args.laf_router_socket,state_directory=args.laf_router_state,models=args.laf_router_model) if args.allow_laf_router else None
  # Ownership transfers to the reviewed constructor, including its failure
  # cleanup; lifecycle owns later draining. Never perform a second12s drain or
  # close receipt handles behind an admitted worker after lifecycle returns.
  adapter=parts.adapter(runtime,router_app=app,allow_writes=args.allow_writes,
    allow_chat_mailbox=args.allow_chat_mailbox or args.first_roundtrip,
    allow_mailbox_grants=args.allow_mailbox_grants,
    allow_codex_pipeline=args.allow_codex_pipeline or args.first_roundtrip,pipeline=pipeline,
    allow_experiments=args.allow_experiments,runtime_project_root=anchor,**binding_options)
  return parts.serve(adapter)
 except BaseException:
  print('LAF stdio startup/lifecycle unavailable; reconcile known attempts before retry. No provider lifecycle repair was attempted.',file=sys.stderr);return 1

if __name__=='__main__':
 ROOT=Path(__file__).resolve().parents[1]
 sys.path[:0]=[str(ROOT/'integration'),str(ROOT/'private_codex/src'),str(ROOT/'public_laf/mcp/src')]
 raise SystemExit(main())
