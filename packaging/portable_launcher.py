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
# Modified 2026-11-21: enforce the supported Python runtime before opening configuration.

"""Local integrated MCP launcher; never installs, starts services or repairs guards."""
# Modified 2026-11-13: explicit NEW-prefix bootstrap/deny-all setup; legacy behavior retained.
# Modified 2026-12-05: select the restricted first-roundtrip stdio profile.
import argparse
import json
import os
from pathlib import Path
import re
import stat
import sys

CAPABILITIES=('chat-mailbox','mailbox-grants','codex-pipeline','experiments')
KEYS={'schema','profile','sdk_python','runtime','runtime_project_root','router_socket','receipt_directory','models','capabilities'}
PATH_KEYS=('sdk_python','runtime','runtime_project_root','router_socket','receipt_directory')
BOOTSTRAP_KEYS=KEYS|{'runtime_source_root'}
FIRST_ROUNDTRIP_KEYS=BOOTSTRAP_KEYS-{'router_socket','receipt_directory','models','capabilities'}
class ConfigError(ValueError):pass

def decode(text):
 def pairs(items):
  result={}
  for k,v in items:
   if k in result:raise ConfigError('Duplicate JSON key')
   result[k]=v
  return result
 def bad(_):raise ConfigError('Nonfinite JSON')
 try:return json.loads(text,object_pairs_hook=pairs,parse_constant=bad)
 except (ValueError,UnicodeError,RecursionError) as e:raise ConfigError('Invalid configuration JSON') from e

def read_config(path):
 path=Path(path)
 if not path.is_absolute():raise ConfigError('Absolute configuration path required')
 for node in (path,*path.parents):
  info=node.lstat()
  if stat.S_ISLNK(info.st_mode) or info.st_uid not in (0,os.getuid()) or info.st_mode & 0o022:
   raise ConfigError('Unsafe owner configuration ancestry')
 fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
 try:
  info=os.fstat(fd)
  if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or stat.S_IMODE(info.st_mode)!=0o600 or info.st_nlink!=1 or not 0<info.st_size<=32768:
   raise ConfigError('Configuration must be private owner regular file, 0600')
  with os.fdopen(fd,'rb',closefd=False) as f:data=f.read(32769)
  if len(data)>32768:raise ConfigError('Configuration too large')
  return decode(data)
 finally:os.close(fd)

# Modified 2027-01-01: refuse the reserved private layout before SDK exec.
# This portable boundary must not import code from the supplied prefix.
def check_unmanaged(path):
 path=Path(path).absolute();resolved=path.resolve()
 for anchor in (path,resolved):
  if '.laf-managed-v1' in anchor.parts:raise ConfigError('Managed generation execution is blocked')
  for root in (anchor,*anchor.parents):
   try:(root/'runtime/private_codex/.runtime/main/managed-generation-denied.json').lstat()
   except (FileNotFoundError,NotADirectoryError):pass
   else:raise ConfigError('Managed generation execution is blocked')
   # The source package can also contain an ordinary public plugin.json.
   # Inspect only bounded regular metadata for the explicit refusal signal.
   try:fd=os.open(root/'plugin.json',os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
   except OSError:continue
   try:
    info=os.fstat(fd)
    if not stat.S_ISREG(info.st_mode) or info.st_uid not in (0,os.getuid()) or not 0<info.st_size<=32768:continue
    raw=os.read(fd,32769)
    if len(raw)!=info.st_size:continue
    # Retain duplicate/contradictory fields for refusal, not acceptance.
    try:pairs=json.loads(raw,object_pairs_hook=tuple)
    except (ValueError,RecursionError):continue
    if isinstance(pairs,tuple) and any((key=='schema' and value==3) or (key=='profile' and value=='managed-generation') for key,value in pairs):
     raise ConfigError('Managed generation execution is blocked')
   finally:os.close(fd)

def arguments(value,root):
 check_unmanaged(root)
 if isinstance(value,dict) and value.get('profile')=='first-roundtrip':
  if type(value.get('schema')) is not int or value['schema']!=2 or set(value)!=FIRST_ROUNDTRIP_KEYS:
   raise ConfigError('Explicit first-roundtrip schema2 configuration required')
  for key in ('sdk_python','runtime','runtime_project_root','runtime_source_root'):
   check_operator_path(value[key])
  runtime_source=Path(value['runtime_source_root'])
  project=Path(value['runtime_project_root'])
  check_bootstrap_anchor(runtime_source,project,Path(value['runtime']))
  if Path(value['runtime'])!=project/'.runtime/main':
   raise ConfigError('The first roundtrip requires the prepared runtime')
  return [value['sdk_python'],'-B',str(runtime_source/'integration/laf_stdio_cli.py'),
          '--runtime',value['runtime'],'--runtime-project-root',str(project),'--first-roundtrip']
 if not isinstance(value,dict) or type(value.get('schema')) is not int or value.get('schema') not in (1,2) or set(value)!=(KEYS if value['schema']==1 else BOOTSTRAP_KEYS) or value.get('profile')!='integrated-32':
  raise ConfigError('Explicit integrated-32 configuration required')
 bootstrap=value['schema']==2
 for key in (*PATH_KEYS,*(('runtime_source_root',) if bootstrap else ())):
  text=value[key]
  if bootstrap and key=='router_socket' and text is None:continue
  check_operator_path(text)
 flags=value['capabilities']
 if not isinstance(flags,list) or len(flags)!=len(CAPABILITIES) or any(not isinstance(x,str) for x in flags) or set(flags)!=set(CAPABILITIES):raise ConfigError('All four supported capabilities must be explicitly selected; no fallback')
 models=value['models']
 unconfigured_router=bootstrap and value['router_socket'] is None and models==[]
 if not isinstance(models,list) or not (0 if unconfigured_router else 1)<=len(models)<=16 or any(not isinstance(x,str) or not re.fullmatch('[a-z][a-z0-9-]{0,63}',x) for x in models) or len(models)!=len(set(models)):raise ConfigError('Explicit unique model allowlist required')
 runtime_source=root/'runtime'
 if bootstrap:
  runtime_source=Path(value['runtime_source_root'])
  check_bootstrap_anchor(runtime_source,Path(value['runtime_project_root']),Path(value['runtime']))
 args=[value['sdk_python'],'-B',str(runtime_source/'integration/laf_stdio_cli.py'),'--runtime',value['runtime'],'--runtime-project-root',value['runtime_project_root']]
 args.extend('--allow-'+x for x in CAPABILITIES)
 if bootstrap:
  if not unconfigured_router:raise ConfigError('Bootstrap plugin configuration is an immutable anchor; use configure-router')
  args.extend(['--allow-laf-router','--laf-bootstrap-bindings'])
 else:
  args.extend(['--allow-laf-router','--laf-router-socket',value['router_socket'],'--laf-router-state',value['receipt_directory']])
  for model in models:args.extend(['--laf-router-model',model])
 return args

def check_operator_path(text):
 if not isinstance(text,str) or not text.startswith('/') or '\0' in text or len(text)>4096 or any(x in ('','..','.') for x in text.split('/')[1:]):
  raise ConfigError('Invalid absolute operator path')
 check_unmanaged(text)

def check_bootstrap_anchor(source,project,runtime):
 if (any(source.parts[i:i+2]==('plugins','cache') for i in range(len(source.parts)-1))
     or project!=source/'private_codex' or not runtime.is_relative_to(project/'.runtime')):
  raise ConfigError('Independent bootstrap runtime anchor required')

def clean_environment():
 return {'PATH':'/usr/bin:/bin','HOME':str(Path.home()),'LANG':'C.UTF-8','PYTHONDONTWRITEBYTECODE':'1'}

def check_entrypoint(args):
 target=Path(args[2])
 if not target.is_file() or target.is_symlink():raise ConfigError('Integrated runtime is not assembled')
 interpreter=Path(args[0]).resolve(strict=True)
 info=interpreter.stat()
 if not stat.S_ISREG(info.st_mode) or info.st_uid not in (0,os.getuid()) or info.st_mode & 0o022 or not os.access(interpreter,os.X_OK):raise ConfigError('Existing SDK interpreter unavailable')
 # The production CLI performs the exact SDK1.30.0 and runtime/UDS/receipt guards.
 # This launcher does not replace those checks or import/install an SDK itself.

def main(argv=None):
 if sys.version_info<(3,12):
  print('LAF requires Python 3.12 or later.',file=sys.stderr);return 1
 parser=argparse.ArgumentParser(description=__doc__)
 parser.add_argument('--config',type=Path,default=Path.home()/'.config/laf/plugin.json')
 parser.add_argument('--check',action='store_true',help='Static configuration/source check, not SDK or service acceptance')
 args=parser.parse_args(argv)
 try:
  root=Path(__file__).resolve().parent
  check_unmanaged(args.config)
  config=read_config(args.config)
  command=arguments(config,root);check_entrypoint(command)
  if args.check:
   print(json.dumps({'status':'configuration_checked','profile':config['profile'],'runtime_not_started':True,'sdk_version_checked':False,'service_or_account_acceptance':False}));return 0
  os.execve(command[0],command,clean_environment())
 except (OSError,ValueError,RuntimeError):
  print('LAF integrated startup unavailable. Check the private operator config and existing SDK/runtime. No installation, repair or fallback was attempted.',file=sys.stderr);return 1
 return 1

if __name__=='__main__':raise SystemExit(main())
