"""Opt-in, bounded app-server gateway. No listener, automatic retry or Chat wake.

The existing executor remains Codex app-server. This ledger only binds client
request keys to its thread/turn IDs and persists an explicit FIFO and cursor.
"""
# Modified 2026-11-13: feature-only provider catalog/immutable effort port; no approval APIs.
# Modified 2026-11-13: NEW bootstrap bindings require the existing pinned HostGateway.
# Modified 2026-12-24: separate terminal answers from opt-in item progress.
# Modified 2026-12-24: require completion notifications and retain owned split finals.
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import time
import uuid

from private_state import _private, _json
# Modified 2026-12-02: report unavailable native operations without claiming readiness.
from codex_app_protocol import (ProtocolUnknown, RpcError,
    validate_model_page, valid_reasoning_effort)

PREFIX = 'codex_'
ID = r'^[0-9a-f-]{36}$'
KEY = r'^[A-Za-z0-9_.:-]{1,128}$'
TERMINAL = {'COMPLETED', 'FAILED', 'CANCELLED'}
HELD = {'DISPATCHING', 'RUNNING', 'WAITING_APPROVAL', 'STOP_REQUESTED', 'UNKNOWN'}
MAX_EVENTS = 4096
MAX_OPS = 512
LEDGER_BYTES = 2 * 1024**2
COMPLETION_RESERVE = 64 * 1024
ANSWER_BYTES = 4096
MAX_FINAL_ITEMS = 128
CATALOG_RESPONSE_BYTES = 20 * 1024
CATALOG_PAGE_SIZE = 20
MAX_PROGRESS_ITEMS = 128
PROGRESS_CATEGORIES = ('commandExecution', 'fileChange', 'mcpToolCall', 'reasoning', 'webSearch')
PROGRESS_INSTRUCTION = (
    'For this task, provide brief progress updates in commentary at meaningful milestones during long-running work. '
    'Keep progress separate from the final answer. Preserve the requested final-answer format exactly. '
    'Do not disclose private reasoning, credentials, or tool payloads.')


class PipelineError(ValueError):
    def __init__(self, code, status='BLOCKED'):
        self.code, self.status = code, status
        super().__init__(code)

    def result(self):
        return {'status': self.status, 'code': self.code, 'automatic_retry': False}


def packed(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'), allow_nan=False)


def digest(value):
    return hashlib.sha256(packed(value).encode()).hexdigest()


def history_corroborates_status(turn, status):
    return (turn.get('status') == status and
            (status != 'interrupted' or type(turn.get('completedAt')) is int))


def opaque(value):
    return isinstance(value, str) and re.fullmatch(r'[A-Za-z0-9_.:-]{1,160}', value)


def terminal_answer(turn, pending=None):
    """Prefer explicit finals. Only old, unphased text can be a fallback."""
    finals, legacy = [], []
    seen = set()
    truncated = turn.get('answer_truncated') is True
    for item in turn.get('items', []):
        if (not isinstance(item, dict) or item.get('type') != 'agentMessage'
                or not isinstance(item.get('text'), str)):
            continue
        if item.get('phase') == 'final_answer':
            # Snapshot order wins. Without an identity each occurrence counts.
            ident = item.get('id')
            if opaque(ident):
                if ident in seen:
                    continue
                seen.add(ident)
            # Even empty messages consume one separator after the first.
            if len(finals) > ANSWER_BYTES:
                truncated = True
                break
            finals.append(item['text'])
        elif item.get('phase') is None:
            legacy.append(item['text'])
    if not finals and pending and (pending['parts'] or pending['truncated']):
        # Even a fully truncated explicit final must suppress legacy text.
        finals = pending['parts'] or ['']
        truncated = truncated or pending['truncated']
    encoded = '\n'.join(finals or legacy).encode()
    return {'answer': encoded[:ANSWER_BYTES].decode('utf-8', errors='ignore'),
            'answer_phase': 'final_answer' if finals else 'unknown',
            'answer_truncated': len(encoded) > ANSWER_BYTES or truncated}


def lost_legacy_final(task):
    # Older ACKs have no pending index. Before completion their answer is
    # null, so the existing truncation bit can mark a lost first item.
    return (task['state'] in HELD and task.get('remote_turn') is not None
            and 'pending_final' not in task and task.get('answer') is None
            and task.get('answer_truncated') is True)


def retain_final(state, task, params):
    # Unlike progress identities, text must never be staged for candidate turns.
    item = params.get('item')
    if (not task.get('remote_turn') or params.get('turnId') != task['remote_turn']
            or task['state'] not in HELD or not isinstance(item, dict) or not opaque(item.get('id'))
            or item.get('type') != 'agentMessage' or item.get('phase') != 'final_answer'
            or not isinstance(item.get('text'), str)):
        return
    legacy = 'pending_final' not in task
    if legacy:
        if task.get('answer') is not None or lost_legacy_final(task):
            return
        task['pending_final'] = {'ids': [], 'parts': [], 'truncated': False}
    pending = task['pending_final']
    parts = pending['parts']
    # Pre-identity ledgers can still supply their prefix, but cannot distinguish
    # a replay from a new item. Never infer identity from the text.
    ids = pending.get('ids')
    key = digest(item['id'])
    if pending['truncated'] or (ids is not None and key in ids):
        return
    # Include the newline before each subsequent part in the same byte budget.
    remaining = ANSWER_BYTES - sum(len(part.encode()) + 1 for part in parts)
    if ids is None or len(ids) >= MAX_FINAL_ITEMS or remaining < 0:
        pending['truncated'] = True
        return
    encoded = item['text'][:remaining + 1].encode()
    ids.append(key)
    parts.append(encoded[:remaining].decode('utf-8', errors='ignore'))
    pending['truncated'] = len(encoded) > remaining
    # JSON escapes can expand a byte sixfold. Check the actual ledger and
    # freeze the prefix on overflow, even if another task later frees space.
    if len(packed(state).encode()) > LEDGER_BYTES - COMPLETION_RESERVE:
        if legacy:
            # Roll back the entire tentative index. JSON true costs one
            # byte less than false, even at the hard ledger limit.
            task.pop('pending_final')
            task['answer_truncated'] = True
            return
        ids.pop()
        parts.pop()
        pending['truncated'] = True


def input_intent(thread_id, prompt, model, queue, reasoning_effort, report_progress, idle_timeout_seconds):
    # Preserve the exact legacy fingerprint when monitoring is off.
    intent = [thread_id, prompt, model, queue]
    if reasoning_effort is not None:
        intent.append({'reasoning_effort': reasoning_effort})
    if report_progress:
        intent.append({'report_progress': True, 'idle_timeout_seconds': idle_timeout_seconds})
    return intent


def text(value):
    if not isinstance(value, str) or not value.strip():
        raise PipelineError('INVALID_TEXT')
    try:
        if len(value.encode()) > 4096: raise PipelineError('TEXT_TOO_LARGE')
    except UnicodeError:
        raise PipelineError('INVALID_TEXT') from None


def validate_policy(policy):
    keys = {'schema', 'workspaces', 'models', 'max_threads', 'max_tasks', 'concurrency', 'timeout_seconds'}
    if not isinstance(policy, dict) or set(policy) != keys or type(policy['schema']) is not int or policy['schema'] not in (1, 2):
        raise PipelineError('INVALID_PIPELINE_POLICY')
    bounds = [('max_threads', 16), ('max_tasks', 32), ('concurrency', 16), ('timeout_seconds', 1800)] if policy['schema'] == 2 else [('max_threads', 8), ('max_tasks', 32), ('concurrency', 2), ('timeout_seconds', 300)]
    for key, cap in bounds:
        if type(policy[key]) is not int or not 1 <= policy[key] <= cap:
            raise PipelineError('INVALID_PIPELINE_BOUND')
    if not isinstance(policy['models'], list) or not 1 <= len(policy['models']) <= 8:
        raise PipelineError('INVALID_MODEL_ALLOWLIST')
    if not all(opaque(m) for m in policy['models']): raise PipelineError('INVALID_MODEL_ALLOWLIST')
    if len(set(policy['models'])) != len(policy['models']): raise PipelineError('INVALID_MODEL_ALLOWLIST')
    if not isinstance(policy['workspaces'], dict) or not 1 <= len(policy['workspaces']) <= 8:
        raise PipelineError('INVALID_WORKSPACES')
    for key, value in policy['workspaces'].items():
        if not isinstance(key, str) or not re.fullmatch(KEY, key) or not isinstance(value, str):
            raise PipelineError('INVALID_WORKSPACE')
        path = Path(value)
        if not path.is_absolute() or any(p.is_symlink() for p in [path, *path.parents]):
            raise PipelineError('UNSAFE_WORKSPACE')
        if str(path.resolve()) != value or not path.is_dir() or path.stat().st_uid != os.getuid():
            raise PipelineError('UNSAFE_WORKSPACE')
    return json.loads(packed(policy))


def tool_definitions():
    ident = {'type': 'string', 'pattern': ID, 'maxLength': 36}
    key = {'type': 'string', 'pattern': KEY, 'maxLength': 128}
    body = {'type': 'string', 'minLength': 1, 'maxLength': 4096}
    model = {'type': 'string', 'minLength': 1, 'maxLength': 160}
    effort = {'type': 'string', 'minLength': 1, 'maxLength': 64}
    task_input = {'thread_id': ident, 'prompt': body, 'model': model, 'reasoning_effort': effort, 'request_key': key,
                  'report_progress': {'type': 'boolean', 'description': 'Expose latest item category and time for long work. Off by default.'},
                  'idle_timeout_seconds': {'type': 'integer', 'minimum': 1, 'maximum': 1799,
                      'description': 'Optional running silence limit. Requires report_progress and must be below timeout_seconds.'}}
    definitions = [
        ('capabilities', {}, [], True),
        ('models_list', {'limit': {'type':'integer','minimum':1,'maximum':20},
                         'cursor': {'type':'string','maxLength':80}}, [], True),
        ('thread_start', {'workspace': key, 'model': model, 'reasoning_effort': effort, 'request_key': key}, ['workspace', 'model', 'request_key'], False),
        ('task_submit', task_input, ['thread_id', 'prompt', 'request_key'], False),
        ('chat_store', task_input, ['thread_id', 'prompt', 'request_key'], False),
        ('chat_queue', {'task_id': ident, 'request_key': key}, ['task_id', 'request_key'], False),
        ('chat_steer', {'thread_id': ident, 'prompt': body, 'request_key': key}, ['thread_id', 'prompt', 'request_key'], False),
        ('threads_list', {'limit': {'type':'integer','minimum':1,'maximum':20},
                          'cursor': {'type':'string','maxLength':80}}, [], True),
        ('task_get', {'task_id': ident}, ['task_id'], True),
        ('events', {'after': {'type': 'integer', 'minimum': 0}, 'limit': {'type': 'integer', 'minimum': 1, 'maximum': 50}}, [], True),
        ('task_cancel', {'task_id': ident, 'request_key': key}, ['task_id', 'request_key'], False),
        ('thread_archive', {'thread_id': ident, 'request_key': key}, ['thread_id', 'request_key'], False),
        ('pipeline_tick', {}, [], False),
    ]
    descriptions = {
        'capabilities': 'Observe approved model/effort choices and a bounded provider catalog page. Discovery is not model execution or billing proof.',
        'models_list': 'Read a bounded fresh provider model/effort page. Unapproved or hidden entries cannot be selected. No inference.',
        'thread_start': 'Create a scoped Codex conversation with a validated model. Does not start a turn.',
        'task_submit': 'Persist input in FIFO, then dispatch if idle. Busy input is queued, never silently steered.',
        'chat_store': 'Store immutable input without executing or queueing it.',
        'chat_queue': 'Queue previously stored input. Explicit tick dispatches when idle.',
        'chat_steer': 'Add text to the exact active turn using expectedTurnId. Cannot change its model.',
        'threads_list': 'Read owned thread/task metadata; never import arbitrary server threads.',
        'task_get': 'Read one task and reconcile its known thread. Never retry generation.',
        'events': ('Read or replay durable Codex event history after a cursor; this tool never creates a subscription. '
                   'Push notifications are a separate MCP Events feature (`events/list` and `events/subscribe`) and '
                   'are available only when that capability is enabled. Use the subscription flow only when the user '
                   'asks for future notifications. This history tool cannot wake a ChatGPT chat.'),
        'task_cancel': 'Cancel pending input or request interrupt. Request acceptance is not confirmed stop.',
        'thread_archive': 'Archive an idle conversation without deleting its ledger or history.',
        'pipeline_tick': 'One bounded reconciliation pass and at most one FIFO dispatch. No resident scheduler.',
    }
    return [{'name': PREFIX + name, 'description': descriptions[name],
             'inputSchema': {'type': 'object', 'properties': props, 'required': required, 'additionalProperties': False},
             'outputSchema': {'type': 'object'},
             'annotations': {'readOnlyHint': read, 'destructiveHint': False, 'idempotentHint': read, 'openWorldHint': False}}
            for name, props, required, read in definitions]


TOOLS = tuple(t['name'] for t in tool_definitions())


def validate_arguments(name, args):
    definition = next((t for t in tool_definitions() if t['name'] == name), None)
    if definition is None or not isinstance(args, dict): raise PipelineError('INVALID_OPERATION')
    schema = definition['inputSchema']
    if set(args) - set(schema['properties']) or set(schema['required']) - set(args):
        raise PipelineError('INVALID_FIELDS')
    for key, value in args.items():
        if key == 'prompt': text(value)
        elif key in ('thread_id', 'task_id'):
            try:
                if not isinstance(value, str) or str(uuid.UUID(value)) != value: raise ValueError()
            except (ValueError, AttributeError): raise PipelineError('INVALID_ID') from None
        elif key in ('workspace', 'request_key'):
            if not isinstance(value, str) or not re.fullmatch(KEY, value): raise PipelineError('INVALID_KEY')
        elif key == 'reasoning_effort':
            if not valid_reasoning_effort(value): raise PipelineError('INVALID_REASONING_EFFORT')
        elif key == 'model':
            if not opaque(value): raise PipelineError('INVALID_MODEL')
        elif key == 'report_progress':
            if type(value) is not bool: raise PipelineError('INVALID_PROGRESS_OPTION')
        elif key == 'idle_timeout_seconds':
            if args.get('report_progress') is not True or type(value) is not int or not 1 <= value < 1800:
                raise PipelineError('INVALID_IDLE_TIMEOUT')
        elif key == 'cursor':
            if not isinstance(value,str) or not re.fullmatch(r'[a-f0-9]{64}:[0-9]{1,6}',value): raise PipelineError('INVALID_CURSOR')
        elif type(value) is not int or value < (1 if key == 'limit' else 0) or (key == 'limit' and value > 50):
            raise PipelineError('INVALID_PAGE')
        elif name in ('codex_threads_list', 'codex_models_list') and value > 20: raise PipelineError('INVALID_PAGE')


class Pipeline:
    def __init__(self, runtime, policy, client, *, instructions, policy_sha256, clock=time.time, admission=None,
                 notification_outbox=None, resource_gate=None):
        from runtime_scope import require_unmanaged
        require_unmanaged(runtime)
        self.root = Path(runtime).absolute()
        if any(p.is_symlink() for p in [self.root, *self.root.parents]): raise PipelineError('UNSAFE_RUNTIME')
        info = self.root.stat()
        if not self.root.is_dir() or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
            raise PipelineError('UNSAFE_RUNTIME')
        self.policy = validate_policy(policy)
        if not isinstance(instructions, str) or not instructions.strip() or not re.fullmatch('[a-f0-9]{64}', policy_sha256):
            raise PipelineError('POLICY_NOT_LOADED')
        self.instructions, self.common_hash = instructions, policy_sha256
        policy_binding = {'policy': self.policy, 'common': policy_sha256}
        if resource_gate is not None:
            policy_binding['admission_mode'] = 'resources'
        self.policy_hash = digest(policy_binding)
        self.client, self.clock = client, clock
        self.admission = admission
        self.resource_gate = resource_gate
        self.notification_outbox = notification_outbox
        self.notification_sync_error = None
        self.loaded = set()
        self.db = self.root / 'codex-pipeline.sqlite3'
        from pipeline_policy_migration import assert_migration_ready
        assert_migration_ready(self.db)
        if not self.db.exists():
            fd = os.open(self.db, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
            os.close(fd)
        _private(self.db, 8 * 1024**2)
        with self._connection() as connection:
            connection.execute('CREATE TABLE IF NOT EXISTS ledger (id INTEGER PRIMARY KEY CHECK(id=1), body TEXT NOT NULL)')
            connection.execute('INSERT OR IGNORE INTO ledger VALUES (1, ?)', (packed({'policy_hash': self.policy_hash, 'threads': {}, 'tasks': {}, 'ops': {}, 'events': []}),))
        # ISSUED survives crashes. Never send it a second time.
        def recover(s):
            if s['policy_hash'] != self.policy_hash: raise PipelineError('PIPELINE_POLICY_CHANGED')
            for op in s['ops'].values():
                if op['status'] == 'ISSUED': op['status'] = 'UNKNOWN'
            for task in s['tasks'].values():
                if task['state'] == 'DISPATCHING': task['state'] = 'UNKNOWN'
        self._mutate(recover)
        self.client.event_sink = self.receive

    @contextmanager
    def _connection(self):
        _private(self.db, 8 * 1024**2)
        conn = sqlite3.connect(self.db, timeout=2, isolation_level=None)
        conn.execute('PRAGMA journal_mode=DELETE')
        conn.execute('PRAGMA synchronous=FULL')
        try:
            conn.execute('BEGIN IMMEDIATE')
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally: conn.close()

    def _mutate(self, fn):
        with self._connection() as conn:
            state = json.loads(conn.execute('SELECT body FROM ledger WHERE id=1').fetchone()[0])
            result = fn(state)
            raw = packed(state)
            if len(raw.encode()) > LEDGER_BYTES: raise PipelineError('LEDGER_CAPACITY')
            conn.execute('UPDATE ledger SET body=? WHERE id=1', (raw,))
            return result

    def _event(self, s, kind, thread=None, task=None, **facts):
        if self.policy['schema'] == 1 and len(s['events']) >= MAX_EVENTS: raise PipelineError('EVENT_CAPACITY')
        event = {'seq': len(s['events']) + 1, 'kind': kind, 'time': self.clock(), **facts}
        if thread: event['thread_id'] = thread
        if task: event['task_id'] = task
        s['events'].append(event)

    def sync_notifications(self):
        """Replay pipeline events into the separate outbox without changing task state."""
        if self.notification_outbox is None:
            return {'status': 'OFF'}
        try:
            result = self.notification_outbox.sync_from_ledger()
            self.notification_sync_error = None
            return {'status': 'SYNCED', 'outbox': result}
        except Exception:
            self.notification_sync_error = 'OUTBOX_SYNC_FAILED'
            return {'status': 'RETRY_LATER', 'code': self.notification_sync_error}

    def _thread(self, s, ident, *, idle=False):
        t = s['threads'].get(ident)
        if not t: raise PipelineError('THREAD_NOT_OWNED')
        if t['archived'] or t.get('closing') or not t.get('remote_id'): raise PipelineError('THREAD_NOT_READY')
        if t.get('native_context_state', 'READY') != 'READY':
            raise PipelineError('NATIVE_CONTEXT_RECONCILIATION_REQUIRED', 'UNKNOWN')
        if idle and t['active_task']: raise PipelineError('THREAD_BUSY')
        return t

    def _task(self, s, ident):
        if ident not in s['tasks']: raise PipelineError('TASK_NOT_OWNED')
        return s['tasks'][ident]

    @staticmethod
    def _duplicate_result(op):
        return {**op.get('result', {'status': 'UNKNOWN' if op['status'] == 'ISSUED' else op['status'],
                **{k: v for k, v in op['context'].items() if k in ('thread_id', 'task_id')}}),
                'duplicate': True, 'automatic_retry': False}

    def _prior_operation(self, key, kind, args):
        # Match before discovery, including when discovery now fails. The
        # reservation checks again atomically after bounded read-only discovery.
        def read(s):
            prior = s['ops'].get(key)
            if not prior: return None
            if prior['fingerprint'] != digest([kind, args]): raise PipelineError('REQUEST_KEY_CONFLICT')
            return self._duplicate_result(prior)
        return self._mutate(read)

    def _operation(self, key, kind, args, prepare, effect, finish):
        fingerprint = digest([kind, args])
        def reserve(s):
            prior = s['ops'].get(key)
            if prior:
                if prior['fingerprint'] != fingerprint: raise PipelineError('REQUEST_KEY_CONFLICT')
                return False, prior
            if self.policy['schema'] == 1 and len(s['ops']) >= MAX_OPS: raise PipelineError('OPERATION_CAPACITY')
            if self.policy['schema'] == 2 and len(packed(s).encode()) > LEDGER_BYTES-COMPLETION_RESERVE:
                emergency_stop = (kind == 'cancel' and args in s['tasks']
                    and s['tasks'][args]['state'] in HELD and not s['tasks'][args]['stop_sent']) if isinstance(args, str) else False
                if not emergency_stop: raise PipelineError('HISTORY_STORAGE_CAPACITY')
            context = prepare(s)
            s['ops'][key] = {'fingerprint': fingerprint, 'kind': kind, 'status': 'ISSUED', 'context': context}
            self._event(s, 'operation_issued', **{'operation': kind, 'request_key_hash': digest(key)})
            if kind == 'dispatch':
                task = s['tasks'][context['task_id']]
                if task.get('report_progress') is True:
                    # Only dispatch can create the index. Its absence persists
                    # ambiguity without needing a single extra byte on overflow.
                    task['progress_items'] = {}
                    if len(packed(s).encode()) > LEDGER_BYTES - COMPLETION_RESERVE:
                        task.pop('progress_items')
            return True, s['ops'][key]
        fresh, op = self._mutate(reserve)
        if not fresh:
            return self._duplicate_result(op)
        try:
            result = effect(op['context'])
        except Exception as error:
            status = 'FAILED' if isinstance(error, RpcError) else 'UNKNOWN'
            capability = error.capability_code if isinstance(error, RpcError) else None
            def failed(s):
                stored = s['ops'][key]
                stored['status'] = status
                stored['result'] = {'status': status, 'automatic_retry': False}
                if capability is not None: stored['result']['code'] = capability
                context = stored['context']
                event_facts = {'operation': kind}
                if 'task_id' in context:
                    task = s['tasks'][context['task_id']]
                    # A refused interrupt/steer does not imply the turn stopped.
                    if kind == 'dispatch':
                        task['state'] = status
                        if capability is not None: task['reason_code'] = capability
                        if status == 'FAILED' and 'reasoning_effort_evidence' in task:
                            task['reasoning_effort_evidence']['turn_transport'] = 'rejected'
                        if status == 'FAILED':
                            task.pop('progress_items', None)
                            s['threads'][task['thread_id']]['active_task'] = None
                            # The notification bridge needs stable routing IDs for a
                            # definitive dispatch failure; never retain server error text.
                            event_facts.update(task_id=task['id'], thread_id=task['thread_id'])
                if kind == 'archive' and status == 'FAILED': s['threads'][context['thread_id']]['closing'] = False
                self._event(s, 'operation_' + status.lower(), **event_facts)
                return stored['result']
            return self._mutate(failed)
        def accept(s):
            output = finish(s, op['context'], result)
            s['ops'][key].update(status='SUCCEEDED', result=output)
            return output
        try:
            return self._mutate(accept)
        except Exception:
            # RPC may already have succeeded. A failed local commit is not a
            # rejected execution and must never invite a new delivery.
            return {'status': 'UNKNOWN', 'automatic_retry': False,
                    **{k: v for k, v in op['context'].items() if k in ('thread_id', 'task_id')}}

    def _catalog(self):
        try:
            account = self.client.request('account/read', {'refreshToken': False})
            if (not isinstance(account, dict) or not isinstance(account.get('account'), dict)
                    or account['account'].get('type') != 'chatgpt'):
                raise PipelineError('SUBSCRIPTION_AUTH_REQUIRED')
            data, cursor, cursors, ids, models = [], None, set(), set(), set()
            for _ in range(4):
                page = self.client.request('model/list', {'includeHidden': False, 'limit': 100,
                    **({'cursor': cursor} if cursor else {})})
                validate_model_page(page)
                for row in page['data']:
                    if row['id'] in ids or row['model'] in models:
                        raise PipelineError('MODEL_CATALOG_INVALID')
                    ids.add(row['id']); models.add(row['model'])
                    data.append({'id': row['id'], 'model': row['model'], 'display_name': row['displayName'],
                        'hidden': row['hidden'], 'is_default': row['isDefault'],
                        'default_reasoning_effort': row['defaultReasoningEffort'],
                        'supported_reasoning_efforts': [e['reasoningEffort'] for e in row['supportedReasoningEfforts']]})
                cursor = page.get('nextCursor')
                if cursor is None: break
                if cursor in cursors: raise PipelineError('MODEL_CATALOG_INVALID')
                cursors.add(cursor)
            if cursor is not None: raise PipelineError('MODEL_CATALOG_BOUND')
            return data
        except RpcError as error:
            raise PipelineError(error.capability_code or 'CATALOG_REJECTED') from None
        except PipelineError:
            raise
        except Exception:
            # Discovery is read-only. Never expose provider/transport exceptions
            # or turn an incomplete page into positive availability.
            raise PipelineError('MODEL_CATALOG_UNKNOWN') from None

    def _model(self, model, catalog=None):
        if model not in self.policy['models']: raise PipelineError('MODEL_NOT_AVAILABLE_OR_ALLOWED')
        row = next((m for m in (self._catalog() if catalog is None else catalog) if m['model'] == model and not m['hidden']), None)
        if row is None: raise PipelineError('MODEL_NOT_AVAILABLE_OR_ALLOWED')
        return row

    @staticmethod
    def _selection(model, requested, row=None):
        if requested is not None and not valid_reasoning_effort(requested):
            raise PipelineError('INVALID_REASONING_EFFORT')
        if requested is None and row is None: raise PipelineError('MODEL_CATALOG_UNKNOWN')
        chosen = row['default_reasoning_effort'] if requested is None else requested
        if row is not None and chosen not in row['supported_reasoning_efforts']:
            raise PipelineError('REASONING_EFFORT_NOT_SUPPORTED')
        result = {'requested_reasoning_effort': requested, 'reasoning_effort': chosen,
            'reasoning_effort_source': 'provider_default' if requested is None else 'explicit',
            'selection_catalog_sha256': digest(row) if row is not None else None}
        result['selection_sha256'] = digest([model, result])
        return result

    @staticmethod
    def _assert_selection(task):
        if 'reasoning_effort' not in task: raise PipelineError('LEGACY_REASONING_EFFORT_MISSING')
        keys = ('requested_reasoning_effort', 'reasoning_effort', 'reasoning_effort_source', 'selection_catalog_sha256')
        if (not valid_reasoning_effort(task['reasoning_effort']) or any(k not in task for k in keys)
                or task.get('selection_sha256') != digest([task['model'], {k: task[k] for k in keys}])):
            raise PipelineError('IMMUTABLE_MODEL_SELECTION_CHANGED')

    @staticmethod
    def _context_effort(result, requested, method):
        echoed = result.get('reasoningEffort')
        if echoed is not None and echoed != requested:
            raise PipelineError('EFFECTIVE_REASONING_EFFORT_MISMATCH', 'UNKNOWN')
        return {'method': method, 'parameter': 'config.model_reasoning_effort',
            'requested': requested, 'transport': 'acknowledged', 'provider_echo': echoed,
            'echo_status': 'matched' if echoed is not None else 'not_reported',
            'actual_execution_verified': False}

    def _public_model(self, row):
        allowed = row['model'] in self.policy['models']
        return {**row, 'operator_allowed': allowed, 'selectable': allowed and not row['hidden'],
            'available': not row['hidden'], 'availability': 'unavailable' if row['hidden'] else 'observed'}

    @staticmethod
    def _projection_bytes(result):
        # ASCII escaping is the conservative public JSON wire representation.
        return len(json.dumps(result, ensure_ascii=True, allow_nan=False).encode())

    def _catalog_page(self, catalog, args, *, base=None, nested=False):
        snapshot, offset = digest(catalog), 0
        if args.get('cursor'):
            prior, raw_offset = args['cursor'].split(':')
            offset = int(raw_offset)
            if prior != snapshot: raise PipelineError('LIST_SNAPSHOT_CHANGED')
            if offset > len(catalog): raise PipelineError('INVALID_CURSOR')
        end = min(len(catalog), offset + args.get('limit', CATALOG_PAGE_SIZE))
        while True:
            page = {'models': [self._public_model(row) for row in catalog[offset:end]],
                'total_models': len(catalog), 'snapshot_sha256': snapshot,
                'next_cursor': snapshot + ':' + str(end) if end < len(catalog) else None,
                'truncated': end < len(catalog)}
            candidate = {**(base or {}), **({'provider_catalog': page} if nested else page)}
            if self._projection_bytes(candidate) <= CATALOG_RESPONSE_BYTES: return page
            end -= 1
            if end <= offset: raise PipelineError('CATALOG_PROJECTION_BOUND')

    def models_list(self, **args):
        base = {'catalog': {'status': 'observed', 'source': 'model/list'},
            'billing_verified': False, 'model_execution_verified': False}
        try: catalog = self._catalog()
        except PipelineError as error:
            return {**base, 'catalog': {'status': 'unknown', 'source': 'model/list', 'code': error.code},
                'models': [], 'total_models': None, 'next_cursor': None, 'truncated': False}
        return {**self._catalog_page(catalog, args, base=base), **base}

    def capabilities(self):
        catalog, failure = None, None
        try: catalog = self._catalog()
        except PipelineError as error: failure = error.code
        available = {m['model']: m for m in catalog or [] if not m['hidden']}
        result = {'models': [self._public_model(available[m]) if m in available else
                    {'model': m, 'available': False, 'operator_allowed': True, 'selectable': False,
                     'availability': 'unknown' if failure else 'unavailable'} for m in self.policy['models']],
                'workspaces': sorted(self.policy['workspaces']),
                'bounds': {k: self.policy[k] for k in ('max_threads', 'max_tasks', 'concurrency', 'timeout_seconds')},
                'policy_sha256': self.common_hash, 'approval': 'notify_only', 'chat_wake': False,
                'resident_scheduler': False, 'billing_verified': False, 'model_execution_verified': False,
                'catalog': {'status': 'unknown' if failure else 'observed', 'source': 'model/list',
                            **({'code': failure} if failure else {})}}
        if getattr(self, 'resource_gate', None) is not None:
            for bound in ('max_threads', 'max_tasks', 'concurrency'): result['bounds'][bound] = None
            result['admission_mode'] = 'resources'
            if getattr(self.resource_gate,'policy',{}).get('providers',{}).get('chatgpt',{}).get('mode')=='feedback':
                result['provider_concurrency_limit']=None
                result['provider_capacity']='unknown'
                result['provider_acceptance']='external_feedback'
        if self.policy['schema'] == 2: result['capacity'] = self._mutate(self.capacity)
        # The MCP envelope exports data twice (text and structuredContent).
        # Keep headroom for escaping, and do not duplicate all option metadata
        # for eight very large approved rows plus their provider page. Trim only
        # the duplicate policy-row metadata, explicitly linking the paged source.
        for index in range(len(result['models']) - 1, -1, -1):
            if self._projection_bytes(result) <= CATALOG_RESPONSE_BYTES // 2: break
            row = result['models'][index]
            if row.get('availability') == 'observed':
                result['models'][index] = {k: row[k] for k in
                    ('model', 'available', 'operator_allowed', 'selectable', 'availability')}
                result['models'][index].update(metadata_truncated=True, metadata_source='codex_models_list')
        result['provider_catalog'] = (self._catalog_page(catalog, {}, base=result, nested=True) if catalog is not None else
            {'models': [], 'total_models': None, 'next_cursor': None, 'truncated': False})
        if self._projection_bytes(result) > CATALOG_RESPONSE_BYTES: raise PipelineError('CATALOG_PROJECTION_BOUND')
        return result

    def capacity(self, s):
        held = [t for t in s['tasks'].values() if t['state'] in HELD]
        threads = {t['thread_id'] for t in held}
        return {'mode': 'cumulative_trial' if self.policy['schema'] == 1 else 'concurrent_execution',
            'active_threads': len(threads), 'held_tasks': len(held),
            'available_execution_slots': None if getattr(self, 'resource_gate', None) is not None else max(0,min(self.policy['concurrency'],self.policy['max_threads'],self.policy['max_tasks'])-len(held)),
            'execution_slots': None if getattr(self, 'resource_gate', None) is not None else min(self.policy['concurrency'], self.policy['max_threads'], self.policy['max_tasks']) if self.policy['schema'] == 2 else self.policy['concurrency'],
            'admission_mode': 'resources' if getattr(self, 'resource_gate', None) is not None else 'legacy',
            'stored_threads': len(s['threads']), 'archived_threads': sum(bool(t.get('archived')) for t in s['threads'].values()),
            'stored_tasks': len(s['tasks']), 'pending_inputs': sum(t['state'] in ('STORED','QUEUED','BLOCKED') for t in s['tasks'].values()),
            'terminal_tasks': sum(t['state'] in TERMINAL for t in s['tasks'].values()),
            'history_bytes': len(packed(s).encode()), 'history_byte_limit': LEDGER_BYTES,
            'completion_reserve_bytes': COMPLETION_RESERVE if self.policy['schema'] == 2 else 0}

    def room(self, s, thread_id):
        if getattr(self, 'resource_gate', None) is not None: return True
        held = [t for t in s['tasks'].values() if t['state'] in HELD]
        if len(held) >= self.policy['concurrency']: return False
        if self.policy['schema'] == 2:
            threads = {t['thread_id'] for t in held}
            if len(held) >= self.policy['max_tasks']: return False
            if thread_id not in threads and len(threads) >= self.policy['max_threads']: return False
        return True

    def listing(self, s, args):
        def thread_view(t):
            return {k:v for k,v in t.items() if k not in ('remote_id','original_remote_id','native_replacements')}
        def task_view(t):return {k:v for k,v in self._view(t).items() if k!='answer'}
        if self.policy['schema']==1 and not args:
            legacy = {'threads':[thread_view(t) for t in s['threads'].values()], 'tasks':[task_view(t) for t in s['tasks'].values()]}
            # Retain the small legacy convenience response, but new immutable
            # settings must not push its duplicated MCP envelope over 64 KiB.
            if self._projection_bytes(legacy) <= CATALOG_RESPONSE_BYTES: return legacy
        records=[]
        for t in s['tasks'].values():
            priority=0 if t['state'] in HELD else 2 if t['state'] not in TERMINAL else 4
            records.append((priority,'task',t['id'],task_view(t)))
        for t in s['threads'].values():
            priority=1 if t.get('active_task') else 5 if t['archived'] else 3
            records.append((priority,'thread',t['id'],thread_view(t)))
        records.sort(key=lambda r:r[:3])
        fingerprint=digest(records);offset=0
        if args.get('cursor'):
            snapshot,raw_offset=args['cursor'].split(':');offset=int(raw_offset)
            if snapshot!=fingerprint:raise PipelineError('LIST_SNAPSHOT_CHANGED')
            if offset>len(records):raise PipelineError('INVALID_CURSOR')
        end=min(len(records),offset+args.get('limit',20))
        while True:
            page=records[offset:end]
            result={'threads':[r[3] for r in page if r[1]=='thread'], 'tasks':[r[3] for r in page if r[1]=='task'],
                'capacity':self.capacity(s),'total_records':len(records),
                'next_cursor':fingerprint+':'+str(end) if end<len(records) else None}
            if self._projection_bytes(result)<16000:return result
            end-=1
            if end<=offset:raise PipelineError('LIST_PROJECTION_BOUND')

    def start(self, workspace, model, request_key, reasoning_effort=None):
        args = [workspace, model] + ([{'reasoning_effort': reasoning_effort}] if reasoning_effort is not None else [])
        prior = self._prior_operation(request_key, 'thread_start', args)
        if prior is not None: return prior
        if workspace not in self.policy['workspaces']: raise PipelineError('WORKSPACE_NOT_ALLOWED')
        selection = self._selection(model, reasoning_effort, self._model(model))
        def prepare(s):
            if self.policy['schema'] == 1 and len(s['threads']) >= self.policy['max_threads']: raise PipelineError('THREAD_CAPACITY')
            ident = str(uuid.uuid4())
            s['threads'][ident] = {'id': ident, 'remote_id': None, 'workspace': workspace, 'model': model,
                                   'active_task': None, 'archived': False, 'closing': False,
                                   **selection}
            return {'thread_id': ident, 'selection_sha256': selection['selection_sha256']}
        def effect(_):
            result = self.client.request('thread/start', {'model': model, 'cwd': self.policy['workspaces'][workspace],
                'developerInstructions': self.instructions, 'approvalPolicy': 'on-request', 'approvalsReviewer': 'user',
                'sandbox': 'read-only', 'ephemeral': False,
                'config': {'model_reasoning_effort': selection['reasoning_effort']}})
            if (result.get('cwd') != self.policy['workspaces'][workspace] or result.get('model') != model
                    or result.get('modelProvider') != 'openai'
                    or result.get('approvalPolicy') != 'on-request' or result.get('approvalsReviewer') != 'user'
                    or result.get('sandbox', {}).get('type') != 'readOnly' or not opaque(result.get('thread', {}).get('id'))):
                raise PipelineError('EFFECTIVE_SCOPE_MISMATCH', 'UNKNOWN')
            self._context_effort(result, selection['reasoning_effort'], 'thread/start')
            return result
        def finish(s, c, result):
            t = s['threads'][c['thread_id']]
            t['remote_id'] = result['thread']['id']
            t['context_reasoning_effort_evidence'] = self._context_effort(result, selection['reasoning_effort'], 'thread/start')
            t.update(native_creation_count=1, native_context_state='READY', history_verified=False)
            if any(other['id'] != t['id'] and other['remote_id'] == t['remote_id'] for other in s['threads'].values()):
                raise PipelineError('REMOTE_THREAD_COLLISION', 'UNKNOWN')
            self.loaded.add(t['id'])
            self._event(s, 'thread_started', t['id'])
            return {'status': 'READY', 'thread_id': t['id'], 'model': model, **selection,
                    'context_reasoning_effort_evidence': t['context_reasoning_effort_evidence']}
        return self._operation(request_key, 'thread_start', args, prepare, effect, finish)

    def replace_empty_context(self, thread_id, request_key, evidence, *, admission=None):
        """Explicit operator recovery only. Never called from normal dispatch."""
        if not isinstance(request_key,str) or not re.fullmatch(KEY,request_key):
            raise PipelineError('INVALID_RECOVERY_KEY')
        keys={'schema','thread_id','ledger_sha256','remote_id_sha256','diagnostic_sha256','diagnostic'}
        if (not isinstance(evidence,dict) or set(evidence)!=keys or type(evidence['schema']) is not int
                or evidence['schema']!=1 or evidence['thread_id']!=thread_id
                or len(packed(evidence).encode())>16384):raise PipelineError('INVALID_EMPTY_CONTEXT_EVIDENCE')
        for field in ['ledger_sha256','remote_id_sha256','diagnostic_sha256']:
            if not isinstance(evidence[field],str) or not re.fullmatch('[a-f0-9]{64}',evidence[field]):
                raise PipelineError('INVALID_EMPTY_CONTEXT_EVIDENCE')
        proof=evidence['diagnostic']
        if (not isinstance(proof,dict) or digest(proof)!=evidence['diagnostic_sha256']
                or proof.get('thread_id')!=thread_id or proof.get('inference_calls')!=0
                or proof.get('new_threads')!=0 or proof.get('cleanup_status')!='RELEASED'
                or proof.get('remote_turn_count',0)!=0 or proof.get('history_unknown') is True
                or not any(c.get('method')=='thread/resume' and c.get('exception_class')=='RpcError'
                    and c.get('rpc_error_code')==-32600 and c.get('reason_categories')==['NO_ROLLOUT']
                    for c in proof.get('checks',[]) if isinstance(c,dict))):
            raise PipelineError('EMPTY_CONTEXT_NOT_PROVEN')
        proof_hash=digest(evidence)
        def prepare(s):
            t=s['threads'].get(thread_id)
            if digest(s)!=evidence['ledger_sha256'] or not t or digest(t.get('remote_id'))!=evidence['remote_id_sha256']:
                raise PipelineError('EMPTY_CONTEXT_EVIDENCE_STALE')
            if (t.get('active_task') or t.get('archived') or t.get('closing') or not t.get('remote_id')
                    or t.get('history_verified') or t.get('native_creation_count',1)!=1
                    or t.get('replacement_attempts',0)!=0 or t.get('native_replacements')):
                raise PipelineError('EMPTY_CONTEXT_RECOVERY_FORBIDDEN')
            starts=[op for op in s['ops'].values() if op['kind']=='thread_start'
                    and op.get('context',{}).get('thread_id')==thread_id and op['status']=='SUCCEEDED']
            if len(starts)!=1 or any(op['kind'] not in ['thread_start','input'] or op['status']!='SUCCEEDED'
                                     for op in s['ops'].values()):
                raise PipelineError('PRIOR_OR_UNKNOWN_EXECUTION_FORBIDS_REPLACEMENT')
            related=[task for task in s['tasks'].values() if task['thread_id']==thread_id]
            if not related or any(task['state'] not in ['STORED','QUEUED'] or task.get('remote_turn')
                    or task.get('deadline') is not None or task.get('pending_turn')
                    or task.get('pending_approval_turn') or task.get('answer') is not None for task in related):
                raise PipelineError('PRIOR_OR_UNKNOWN_EXECUTION_FORBIDS_REPLACEMENT')
            if any(e['kind'] not in ['operation_issued','thread_started','input_stored','input_queued'] for e in s['events']):
                raise PipelineError('UNKNOWN_HISTORY_FORBIDS_REPLACEMENT')
            self._assert_selection(t)
            for task in related: self._assert_selection(task)
            t['replacement_attempts']=1
            t['original_remote_id']=t.get('original_remote_id',t['remote_id'])
            t['native_context_state']='REPLACEMENT_PENDING'
            return {'thread_id':thread_id,'previous_remote_id':t['remote_id'],'model':t['model'],
                    'workspace':t['workspace'],'proof_sha256':proof_hash,'reasoning_effort':t['reasoning_effort']}
        def effect(c):
            if admission is not None:admission()
            row=self._model(c['model'])
            if c['reasoning_effort'] not in row['supported_reasoning_efforts']:
                raise PipelineError('REASONING_EFFORT_NOT_SUPPORTED')
            result=self.client.request('thread/start',{'model':c['model'],'cwd':self.policy['workspaces'][c['workspace']],
                'developerInstructions':self.instructions,'approvalPolicy':'on-request','approvalsReviewer':'user',
                'sandbox':'read-only','ephemeral':False,'config':{'model_reasoning_effort':c['reasoning_effort']}})
            if (not opaque(result.get('thread',{}).get('id')) or result['thread']['id']==c['previous_remote_id']
                    or result.get('model')!=c['model'] or result.get('cwd')!=self.policy['workspaces'][c['workspace']]
                    or result.get('modelProvider')!='openai' or result.get('approvalPolicy')!='on-request'
                    or result.get('approvalsReviewer')!='user' or result.get('sandbox',{}).get('type')!='readOnly'):
                raise PipelineError('REPLACEMENT_SCOPE_MISMATCH','UNKNOWN')
            self._context_effort(result,c['reasoning_effort'],'thread/start')
            return result
        def finish(s,c,result):
            t=s['threads'][thread_id];remote=result['thread']['id']
            if any(other['id']!=thread_id and other.get('remote_id')==remote for other in s['threads'].values()):
                raise PipelineError('REMOTE_THREAD_COLLISION','UNKNOWN')
            t['native_replacements']=[{'previous_remote_id':c['previous_remote_id'],'remote_id':remote,
                'reason':'EMPTY_NO_ROLLOUT','proof_sha256':proof_hash,'request_key_hash':digest(request_key)}]
            t.update(remote_id=remote,native_creation_count=2,native_context_state='READY',history_verified=False,
                context_reasoning_effort_evidence=self._context_effort(result,c['reasoning_effort'],'thread/start'))
            self.loaded.add(thread_id)
            self._event(s,'native_context_replaced',thread_id,native_creation_count=2,reason_code='EMPTY_NO_ROLLOUT')
            return {'status':'READY','thread_id':thread_id,'native_creation_count':2}
        try:
            output=self._operation(request_key,'native_context_replace',[thread_id,proof_hash],prepare,effect,finish)
            if output.get('status') not in ['READY']:
                def uncertain(s):
                    t=s['threads'].get(thread_id)
                    if t and t.get('native_context_state')=='REPLACEMENT_PENDING':
                        t['native_context_state']='REPLACEMENT_UNKNOWN'
                self._mutate(uncertain)
            return output
        except Exception:
            # A committed intent/unknown ACK must never become a generic retry.
            def preserve(s):
                t=s['threads'].get(thread_id)
                if t and t.get('native_context_state')=='REPLACEMENT_PENDING':t['native_context_state']='REPLACEMENT_UNKNOWN'
            self._mutate(preserve)
            raise

    def store(self, thread_id, prompt, request_key, model=None, reasoning_effort=None, *, queue=False, dispatch_now=False,
              report_progress=False, idle_timeout_seconds=None):
        text(prompt)
        if type(report_progress) is not bool: raise PipelineError('INVALID_PROGRESS_OPTION')
        if idle_timeout_seconds is not None and (not report_progress or type(idle_timeout_seconds) is not int
                or not 1 <= idle_timeout_seconds < self.policy['timeout_seconds']):
            raise PipelineError('INVALID_IDLE_TIMEOUT')
        args = input_intent(thread_id, prompt, model, queue, reasoning_effort, report_progress, idle_timeout_seconds)
        prior = self._prior_operation(request_key, 'input', args)
        if prior is not None: return prior
        thread = self._mutate(lambda s: dict(self._thread(s, thread_id)))
        chosen = model or thread['model']
        if chosen not in self.policy['models']: raise PipelineError('MODEL_NOT_ALLOWED')
        # Explicit intent can be saved offline without claiming entitlement.
        # Omission, unlike an explicit value, requires a freshly observed default.
        catalog = self._catalog() if reasoning_effort is None else None
        selection = self._selection(chosen, reasoning_effort,
            self._model(chosen, catalog) if catalog is not None else None)
        def prepare(s):
            self._thread(s, thread_id)
            if self.policy['schema'] == 1 and len(s['tasks']) >= self.policy['max_tasks']: raise PipelineError('TASK_CAPACITY')
            ident = str(uuid.uuid4())
            s['tasks'][ident] = {'id': ident, 'thread_id': thread_id, 'model': chosen, 'prompt': prompt, **selection,
                'reasoning_effort_evidence': {'turn_parameter': 'effort', 'turn_transport': 'not_sent',
                    'turn_provider_echo': 'not_available', 'actual_execution_verified': False},
                'prompt_sha256': digest(prompt), 'state': 'QUEUED' if queue else 'STORED', 'remote_turn': None,
                'deadline': None, 'answer': None, 'answer_truncated': False, 'stop_sent': False,
                'queue_seq': len(s['events']) if queue else None, 'pending_turn': None, 'pending_approval_turn': None}
            if report_progress:
                s['tasks'][ident]['report_progress'] = True
                if idle_timeout_seconds is not None:
                    s['tasks'][ident]['idle_timeout_seconds'] = idle_timeout_seconds
            self._event(s, 'input_queued' if queue else 'input_stored', thread_id, ident)
            return {'task_id': ident, 'selection_sha256': selection['selection_sha256']}
        result = self._operation(request_key, 'input', args, prepare, lambda c: c,
            lambda s, c, _: self._view(self._task(s, c['task_id'])))
        # Reuse only the immediately preceding fresh read in this synchronous
        # submit. A delayed FIFO dispatch always rediscovers provider support.
        if dispatch_now and not result.get('duplicate') and 'id' in result:
            self._dispatch(catalog=catalog)
        return result

    @staticmethod
    def _view(t):
        if lost_legacy_final(t):
            t = {**t, 'answer_truncated': False}
        return {k: v for k, v in t.items() if k not in ('pending_final', 'progress_items', 'prompt', 'remote_turn', 'stop_sent', 'pending_turn', 'pending_approval_turn', 'resource_token', 'resource_binding', 'provider_feedback_pending', 'provider_error_pending', 'provider_feedback_uncertain', 'provider_error_uncertain', 'pending_provider_turns', 'pending_provider_turn_overflow', 'pending_provider_error_overflow')}

    def queue(self, task_id, request_key):
        def prepare(s):
            task = self._task(s, task_id)
            self._thread(s, task['thread_id'])
            if task['state'] != 'STORED': raise PipelineError('INPUT_NOT_STORED')
            self._assert_selection(task)
            task['state'] = 'QUEUED'
            task['queue_seq'] = len(s['events'])
            self._event(s, 'input_queued', task['thread_id'], task_id)
            return {'task_id': task_id}
        return self._operation(request_key, 'queue', task_id, prepare, lambda c: c,
                               lambda s, c, _: self._view(self._task(s, c['task_id'])))

    def _blocked_before_turn(self, ident, reason):
        def block(s):
            current = self._task(s, ident)
            if current['state'] == 'QUEUED':
                current.update(state='BLOCKED', reason_code=reason, execution_started=False)
                self._event(s, 'task_blocked', current['thread_id'], ident, reason_code=reason)
            return self._view(current)
        return self._mutate(block)

    def _dispatch(self, *, catalog=None):
        def candidate(s):
            if getattr(self, 'resource_gate', None) is None and sum(t['state'] in HELD for t in s['tasks'].values()) >= self.policy['concurrency']: return None
            pending = sorted((t for t in s['tasks'].values() if t['state'] == 'QUEUED'), key=lambda t: t['queue_seq'])
            return next((t['id'] for t in pending if not s['threads'][t['thread_id']]['active_task']
                         and not s['threads'][t['thread_id']].get('closing')
                         and not s['threads'][t['thread_id']]['archived'] and self.room(s, t['thread_id'])), None)
        ident = self._mutate(candidate)
        if not ident: return {'status': 'IDLE_OR_HELD'}
        task = self._mutate(lambda s: dict(self._task(s, ident)))
        try: self._assert_selection(task)
        except PipelineError as error: return self._blocked_before_turn(ident, error.code)
        if self.admission is not None and not self.admission(): return {'status': 'SHARED_BUDGET_HELD'}
        try:self._mutate(lambda s:self._thread(s,task['thread_id'],idle=True))
        except PipelineError as error:return {'status':'BLOCKED','code':error.code,'task_id':ident}
        resource_gate = getattr(self, 'resource_gate', None)
        if resource_gate is not None:
            from resource_admission import AdmissionWait
            try:
                token = resource_gate.reserve(task)
                binding = resource_gate.binding(task)
                def bind_grant(s):
                    current = self._task(s, ident)
                    if current['state'] != 'QUEUED': raise PipelineError('NOT_QUEUED')
                    current.update(resource_token=token, resource_binding=binding)
                    current.pop('resource_wait_reason', None)
                    return dict(current)
                task = self._mutate(bind_grant)
            except AdmissionWait as error:
                self._mutate(lambda s: self._task(s, ident).update(resource_wait_reason=error.code))
                return {'status': 'QUEUED', 'task_id': ident, 'waiting_reason': error.code}
        try:
            row = self._model(task['model'], catalog)
            if task['reasoning_effort'] not in row['supported_reasoning_efforts']:
                raise PipelineError('REASONING_EFFORT_NOT_SUPPORTED')
        except PipelineError as error:
            return self._blocked_before_turn(ident, error.code)
        # app-server restart does not imply a loaded thread. Resume only the
        # exact owned thread, with the same fixed policy; never import by path.
        if task['thread_id'] not in self.loaded:
            thread = self._mutate(lambda s: dict(self._thread(s, task['thread_id'], idle=True)))
            try:
                result = self.client.request('thread/resume', {'threadId': thread['remote_id'], 'excludeTurns': True,
                    'model': task['model'], **({'modelProvider': 'openai'} if resource_gate is not None else {}),
                    'cwd': self.policy['workspaces'][thread['workspace']],
                    'developerInstructions': self.instructions, 'approvalPolicy': 'on-request',
                    'approvalsReviewer': 'user', 'sandbox': 'read-only',
                    'config': {'model_reasoning_effort': task['reasoning_effort']}})
            except RpcError as error:
                if self.policy['schema'] == 1 and error.capability_code is None: raise
                return self._blocked_before_turn(ident, error.capability_code or 'RESUME_REJECTED')
            if (result.get('thread', {}).get('id') != thread['remote_id'] or result.get('model') != task['model']
                    or result.get('modelProvider') != 'openai'
                    or result.get('cwd') != self.policy['workspaces'][thread['workspace']]
                    or result.get('approvalPolicy') != 'on-request' or result.get('approvalsReviewer') != 'user'
                    or result.get('sandbox', {}).get('type') != 'readOnly'):
                # A validated reply with the wrong scope proves no turn was
                # dispatched. Persist a blocker instead of auto-resuming on
                # every daemon tick. Never import or execute the other scope.
                def block_resume(s):
                    current = self._task(s, ident)
                    current.update(state='BLOCKED', reason_code='RESUME_SCOPE_MISMATCH', execution_started=False)
                    self._event(s, 'task_blocked', current['thread_id'], ident,
                                reason_code='RESUME_SCOPE_MISMATCH')
                    return self._view(current)
                return self._mutate(block_resume)
            try:
                evidence = self._context_effort(result, task['reasoning_effort'], 'thread/resume')
            except PipelineError:
                return self._blocked_before_turn(ident, 'RESUME_REASONING_EFFORT_MISMATCH')
            self._mutate(lambda s:s['threads'][thread['id']].update(context_reasoning_effort_evidence=evidence))
            self.loaded.add(thread['id'])
        if resource_gate is not None:
            try: resource_gate.authorize(task)
            except AdmissionWait as error:
                self._mutate(lambda s: self._task(s, ident).update(resource_wait_reason=error.code))
                return {'status': 'QUEUED', 'task_id': ident, 'waiting_reason': error.code}
        selection_sha256 = task['selection_sha256']
        def prepare(s):
            task = self._task(s, ident)
            thread = self._thread(s, task['thread_id'], idle=True)
            if task['state'] != 'QUEUED': raise PipelineError('NOT_QUEUED')
            self._assert_selection(task)
            if task['selection_sha256'] != selection_sha256: raise PipelineError('IMMUTABLE_MODEL_SELECTION_CHANGED')
            if not self.room(s, task['thread_id']): raise PipelineError('CONCURRENCY_HELD')
            now = self.clock()
            task['state'], task['deadline'] = 'DISPATCHING', now + self.policy['timeout_seconds']
            if 'idle_timeout_seconds' in task:
                task['idle_deadline'] = min(task['deadline'], now + task['idle_timeout_seconds'])
            thread['active_task'] = ident
            task['reasoning_effort_evidence']['turn_transport'] = 'outcome_unknown'
            if 'context_reasoning_effort_evidence' in thread:
                task['context_reasoning_effort_evidence'] = dict(thread['context_reasoning_effort_evidence'])
            return {'task_id': ident, 'remote_thread': thread['remote_id'], 'selection_sha256': task['selection_sha256']}
        def finish(s, c, result):
            task = self._task(s, ident)
            turn = result['turn']
            if not opaque(turn.get('id')): raise PipelineError('INVALID_TURN', 'UNKNOWN')
            task['remote_turn'] = turn['id']
            # Reserve the truncation flag at binding so a storage refusal
            # on the first item needs no additional ledger space.
            task['pending_final'] = {'ids': [], 'parts': [], 'truncated': False}
            # Only the acknowledged turn may consume replay capacity after binding.
            if 'progress_items' in task:
                prefix = digest(turn['id']) + ':'
                task['progress_items'] = {key[len(prefix):]: edge for key, edge in task['progress_items'].items()
                                          if key.startswith(prefix)}
            task['reasoning_effort_evidence']['turn_transport'] = 'acknowledged'
            if task['state'] in ('DISPATCHING', 'UNKNOWN'): task['state'] = 'RUNNING'
            candidates=task.pop('pending_provider_turns',{})
            pending=candidates.get(turn['id']) or task.pop('pending_turn',None)
            overflow=task.pop('pending_provider_turn_overflow',False)
            error_overflow=task.pop('pending_provider_error_overflow',False)
            if (overflow or error_overflow) and pending is None:
                task.update(state='UNKNOWN',provider_feedback_uncertain=True,reason_code='PROVIDER_FEEDBACK_PERSISTENCE_UNKNOWN')
                if error_overflow:task['provider_error_uncertain']=True
            if pending and pending.get('id') == turn['id']:
                if pending.get('preack_error') is True:self.resource_gate.stage_preack_error(s,task,pending)
                self._adopt_turn(s,task,pending,terminal_event='status' in pending)
            self._adopt_turn(s, task, turn)
            if task.pop('pending_approval_turn', None) == turn['id'] and task['state'] not in TERMINAL:
                task['state'] = 'WAITING_APPROVAL'
                self._event(s, 'approval_waiting', task['thread_id'], ident, automatic_approval=False)
            self._event(s, 'turn_bound', task['thread_id'], ident)
            return self._view(task)
        turn_input = [{'type': 'text', 'text': task['prompt'], 'text_elements': []}]
        if task.get('report_progress') is True:
            turn_input.append({'type': 'text', 'text': PROGRESS_INSTRUCTION, 'text_elements': []})
        result=self._operation('dispatch:' + ident, 'dispatch', ident, prepare,
            lambda c: self.client.request('turn/start', {'threadId': c['remote_thread'], 'clientUserMessageId': ident,
                'model': task['model'], 'effort': task['reasoning_effort'], 'input': turn_input,
                'cwd': self.policy['workspaces'][self._mutate(lambda s: self._thread(s, task['thread_id'])['workspace'])],
                'approvalPolicy': 'on-request', 'approvalsReviewer': 'user', 'sandboxPolicy': {'type': 'readOnly'}}), finish)
        if getattr(getattr(self,'resource_gate',None),'policy',{}).get('schema')==3:
            self.resource_gate.flush_feedback()
            if isinstance(result,dict) and result.get('id')==ident:
                result={**result,**self._mutate(lambda s:self._view(self._task(s,ident)))}
        return result

    def _adopt_turn(self, s, task, turn, *, history=False, terminal_event=False):
        mapping = {'completed': 'COMPLETED', 'failed': 'FAILED', 'interrupted': 'CANCELLED'}
        state = mapping.get(turn.get('status'))
        if not task.get('remote_turn') or turn.get('id')!=task['remote_turn']:return
        if history and state == 'CANCELLED' and not history_corroborates_status(turn, 'interrupted'):
            return
        if not state:
            if terminal_event and getattr(getattr(self,'resource_gate',None),'policy',{}).get('schema')==3:
                from resource_admission import provider_restriction
                task.update(state='UNKNOWN',provider_feedback_uncertain=True,reason_code='PROVIDER_FEEDBACK_PERSISTENCE_UNKNOWN')
                try:
                    if turn.get('provider_restriction') is True or provider_restriction(data=turn.get('error')):
                        self.resource_gate.stage_preack_error(s,task,turn)
                except Exception:pass  # The uncertainty barrier remains until exact history.
            return
        if getattr(getattr(self,'resource_gate',None),'policy',{}).get('schema')==3:
            try:
                self.resource_gate.stage_terminal(s,task,turn,history=history)
                if task.get('provider_feedback_uncertain') or task.get('provider_error_uncertain'):
                    task.update(state='UNKNOWN',reason_code='PROVIDER_FEEDBACK_PERSISTENCE_UNKNOWN')
                    return
            except Exception:
                task.update(state='UNKNOWN',provider_feedback_uncertain=True,reason_code='PROVIDER_FEEDBACK_PERSISTENCE_UNKNOWN')
                return
        if task['state'] in TERMINAL: return
        pending = ({'parts': [], 'truncated': True} if lost_legacy_final(task)
                   else task.pop('pending_final', None))
        task.update(state=state, **terminal_answer(turn, pending))
        task.pop('progress_items', None)
        if (task.get('reason_code')=='PROVIDER_FEEDBACK_PERSISTENCE_UNKNOWN'
                and not any(task.get(key) for key in ('provider_feedback_pending','provider_error_pending','provider_feedback_uncertain','provider_error_uncertain'))):task.pop('reason_code')
        if s['threads'][task['thread_id']]['active_task']==task['id']:s['threads'][task['thread_id']]['active_task']=None
        self._event(s, 'task_' + state.lower(), task['thread_id'], task['id'])

    def refresh(self, task_id):
        task, thread = self._mutate(lambda s: (dict(self._task(s, task_id)), dict(s['threads'][self._task(s, task_id)['thread_id']])) )
        if task['state'] not in HELD: return self._view(task)
        if not thread.get('remote_id'): return {**self._view(task), 'reconciliation': 'UNKNOWN'}
        try:
            result = self.client.request('thread/read', {'threadId': thread['remote_id'], 'includeTurns': True})
            remote = result['thread']
            if remote.get('id') != thread['remote_id']: raise PipelineError('THREAD_MISMATCH')
            def reconcile(s):
                task = self._task(s, task_id)
                turns = remote.get('turns', [])
                turn = next((t for t in turns if t.get('id') == task['remote_turn']), None)
                if turn: self._adopt_turn(s,task,turn,history=True)
                # A lost turn/start acknowledgement cannot be inferred from list order.
                if task['remote_turn'] is None: task['state'] = 'UNKNOWN'
                flags = remote.get('status', {}).get('activeFlags', [])
                if 'waitingOnApproval' in flags and task['state'] not in TERMINAL and task['state'] != 'WAITING_APPROVAL' and not task.get('stop_sent'):
                    task['state'] = 'WAITING_APPROVAL'
                    self._event(s, 'approval_waiting', task['thread_id'], task_id, automatic_approval=False)
                return self._view(task)
            result=self._mutate(reconcile)
            if getattr(getattr(self,'resource_gate',None),'policy',{}).get('schema')==3:
                ready=self.resource_gate.flush_feedback()
                result=self._mutate(lambda s:self._view(self._task(s,task_id)))
                if not ready:result.update(reconciliation='UNKNOWN',automatic_retry=False)
            return result
        except (ProtocolUnknown, RpcError) as error:
            # Modified 2026-11-15: notifications can advance the task while the
            # read is in flight. Keep that state without treating a failed read
            # as verified history or permission to replay the turn.
            capability = error.capability_code if isinstance(error, RpcError) else None
            return self._mutate(lambda s: {**self._view(self._task(s, task_id)),
                'reconciliation': 'UNKNOWN', 'automatic_retry': False,
                **({'reconciliation_code': capability} if capability else {})})

    def steer(self, thread_id, prompt, request_key):
        def prepare(s):
            thread = self._thread(s, thread_id)
            task = self._task(s, thread['active_task'])
            if task['state'] != 'RUNNING' or not task['remote_turn']: raise PipelineError('TURN_NOT_STEERABLE')
            return {'task_id': task['id'], 'threadId': thread['remote_id'], 'turnId': task['remote_turn']}
        def finish(s, c, result):
            if result.get('turnId') != c['turnId']: raise PipelineError('STEER_TURN_MISMATCH', 'UNKNOWN')
            return {'status': 'INPUT_ACCEPTED', 'task_id': c['task_id']}
        return self._operation(request_key, 'steer', [thread_id, prompt], prepare,
            lambda c: self.client.request('turn/steer', {'threadId': c['threadId'], 'expectedTurnId': c['turnId'],
                'clientUserMessageId': request_key, 'input': [{'type': 'text', 'text': prompt, 'text_elements': []}]}),
            finish)

    def cancel(self, task_id, request_key):
        def prepare(s):
            task = self._task(s, task_id)
            thread = self._thread(s, task['thread_id'])
            if task['state'] in TERMINAL: return {'task_id': task_id, 'local': True}
            if task['state'] in ('STORED', 'QUEUED', 'BLOCKED'):
                task['state'] = 'CANCELLED'
                self._event(s, 'task_cancelled', task['thread_id'], task_id)
                return {'task_id': task_id, 'local': True}
            if not task['remote_turn']: raise PipelineError('UNKNOWN_TURN_REQUIRES_RECONCILIATION', 'UNKNOWN')
            if task['stop_sent']: raise PipelineError('STOP_ALREADY_REQUESTED')
            task['state'], task['stop_sent'] = 'STOP_REQUESTED', True
            return {'task_id': task_id, 'local': False, 'threadId': thread['remote_id'], 'turnId': task['remote_turn']}
        return self._operation(request_key, 'cancel', task_id, prepare,
            lambda c: {} if c['local'] else self.client.request('turn/interrupt', {'threadId': c['threadId'], 'turnId': c['turnId']}),
            lambda s, c, _: {'status': self._task(s, task_id)['state'], 'stop_confirmed': self._task(s, task_id)['state'] in TERMINAL})

    def archive(self, thread_id, request_key):
        def prepare(s):
            thread = self._thread(s, thread_id, idle=True)
            if any(t['thread_id'] == thread_id and t['state'] not in TERMINAL for t in s['tasks'].values()):
                raise PipelineError('UNRESOLVED_INPUT')
            thread['closing'] = True
            return {'thread_id': thread_id, 'remote_id': thread['remote_id']}
        def finish(s, c, _):
            s['threads'][thread_id]['archived'] = True
            s['threads'][thread_id]['closing'] = False
            self._event(s, 'thread_archived', thread_id)
            return {'status': 'ARCHIVED', 'thread_id': thread_id, 'history_preserved': True}
        return self._operation(request_key, 'archive', thread_id, prepare,
            lambda c: self.client.request('thread/archive', {'threadId': c['remote_id']}), finish)

    def _progress(self, s, task, method, params):
        turn = params.get('turnId')
        if (task.get('report_progress') is not True or task['stop_sent']
                or not opaque(params.get('threadId')) or not opaque(turn)):
            return
        preack = task['state'] == 'DISPATCHING' and task['remote_turn'] is None
        if not preack and (task['state'] != 'RUNNING' or turn != task['remote_turn']):
            return
        item = params.get('item')
        if not isinstance(item, dict) or not opaque(item.get('id')):
            return
        category = item.get('type')
        if category == 'agentMessage' and item.get('phase') == 'commentary':
            category = 'commentary'
        elif category not in PROGRESS_CATEGORIES:
            return

        # Remember item identity, never its contents. A completion may be the
        # first observation. Never evict an identity and accept its replay.
        seen = task.get('progress_items')
        if seen is None:
            return
        key = digest([turn, item['id']])
        if preack:
            # Keep one bounded index across all candidate turns until turn/start replies.
            key = digest(turn) + ':' + key
        if key in seen and (method != 'item/completed' or seen[key] != category):
            return
        now = self.clock()
        if (now + self.policy['timeout_seconds'] < task['deadline']
                or now < task.get('progress', {}).get('at', 0) or now >= task['deadline']
                or now >= task.get('idle_deadline', task['deadline'])):
            return
        # Only binding can free identity slots. A full bound index can
        # still track completions without ever admitting the skipped key.
        if key not in seen and len(seen) >= MAX_PROGRESS_ITEMS:
            if preack:
                task.pop('progress_items')
            return
        # Ledger space can recover even after binding. Drop the index so
        # a lost observation cannot refresh silence on replay or restart.
        if len(packed(s).encode()) + 512 > LEDGER_BYTES - COMPLETION_RESERVE:
            task.pop('progress_items')
            return
        seen[key] = category if method == 'item/started' else None
        # A pre-ACK observation can suppress an exact replay after binding,
        # but cannot establish a turn, report progress or reset silence.
        if preack:
            return
        task['progress'] = {'category': category, 'at': now}
        if 'idle_timeout_seconds' in task:
            task['idle_deadline'] = min(task['deadline'], now + task['idle_timeout_seconds'])

    def receive(self, message):
        # Only recognized metadata is exported. Approval IDs are not capabilities.
        if not isinstance(message, dict): return
        event = message
        message = event.get('message', event)
        if not isinstance(message, dict) or not isinstance(message.get('params'), dict): return
        method, params = message.get('method'), message['params']
        if method in ('turn/completed', 'item/completed', 'item/started'):
            # Accept raw notifications and ProtocolClient events. Never treat a
            # server request or a mixed response envelope as lifecycle evidence.
            if ('message' in event or 'kind' in event) and event.get('kind') != 'notification':
                return
            if (not opaque(params.get('threadId')) or event.get('known', True) is not True
                    or any('id' in frame or 'result' in frame or 'error' in frame
                           or frame.get('jsonrpc', '2.0') != '2.0' for frame in (event, message))):
                return
        if getattr(getattr(self,'resource_gate',None),'policy',{}).get('schema')==3:self.resource_gate.notification(message)
        def accept(s):
            thread = next((t for t in s['threads'].values() if t['remote_id'] == params.get('threadId')), None)
            if not thread: return
            if method == 'thread/archived' and thread.get('closing'):
                thread.update(archived=True, closing=False)
                self._event(s, 'thread_archived', thread['id'])
            if not thread['active_task']: return
            task = self._task(s, thread['active_task'])
            if getattr(getattr(self,'resource_gate',None),'policy',{}).get('schema')==3:
                if method=='error' and type(params.get('willRetry')) is bool:
                    if task.get('remote_turn') and params.get('turnId')==task['remote_turn']:
                        self.resource_gate.turn_error(task,params.get('error'))
                    elif task['state']=='DISPATCHING' and task['remote_turn'] is None and opaque(params.get('turnId')):
                        from resource_admission import provider_restriction
                        if provider_restriction(data=params.get('error')):
                            candidates=task.setdefault('pending_provider_turns',{});native=params['turnId']
                            if native in candidates or len(candidates)<32:
                                candidates.setdefault(native,{'id':native})['preack_error']=True
                            else:task['pending_provider_error_overflow']=True
            if method in ('item/started', 'item/completed'):
                if method == 'item/completed':
                    retain_final(s, task, params)
                self._progress(s, task, method, params)
            elif method == 'turn/completed':
                turn = params.get('turn')
                if (not isinstance(turn, dict) or not opaque(turn.get('id'))
                        or not isinstance(turn.get('status'), str) or not isinstance(turn.get('items'), list)):
                    return
                if task['remote_turn'] and turn.get('id') == task['remote_turn']: self._adopt_turn(s,task,turn,terminal_event=True)
                elif task['state'] == 'DISPATCHING' and task['remote_turn'] is None:
                    # Retain only bounded answer text, never command/tool payloads.
                    answer = terminal_answer(turn)
                    provider = getattr(getattr(self, 'resource_gate', None), 'policy', {}).get('schema') == 3
                    if provider:
                        candidates = task.setdefault('pending_provider_turns', {})
                        previous = candidates.get(turn['id'], {})
                    else:
                        previous = task.get('pending_turn') or {}
                    # A sparse duplicate before binding cannot erase an explicit final.
                    if (answer['answer_phase'] != 'final_answer' and previous.get('id') == turn['id']
                            and previous.get('status') == turn['status']):
                        prior = terminal_answer(previous)
                        if prior['answer_phase'] == 'final_answer':
                            answer = prior
                    compact = {'id': turn['id'], 'status': turn.get('status'),
                        'answer_truncated': answer['answer_truncated'],
                        'items': [{'type': 'agentMessage', 'text': answer['answer'],
                                   'phase': 'final_answer' if answer['answer_phase'] == 'final_answer' else None}]}
                    if provider:
                        from resource_admission import provider_restriction
                        import provider_control
                        compact['provider_restriction']=provider_restriction(data=turn.get('error')) or previous.get('provider_restriction') is True
                        compact['preack_error']=previous.get('preack_error') is True
                        compact['provider_error_unknown']=previous.get('provider_error_unknown') is True or ('error' in turn and not provider_control.terminal_error_complete(turn['error']))
                        if turn['id'] in candidates or len(candidates)<32:candidates[turn['id']]=compact
                        else:task['pending_provider_turn_overflow']=True
                    else:task['pending_turn']=compact
            elif method in ('item/commandExecution/requestApproval', 'item/fileChange/requestApproval', 'item/permissions/requestApproval'):
                if task['remote_turn'] and params.get('turnId') == task['remote_turn'] and task['state'] != 'WAITING_APPROVAL' and not task.get('stop_sent'):
                    task['state'] = 'WAITING_APPROVAL'
                    self._event(s, 'approval_waiting', thread['id'], task['id'], automatic_approval=False)
                elif task['state'] == 'DISPATCHING' and task['remote_turn'] is None and opaque(params.get('turnId')):
                    task['pending_approval_turn'] = params['turnId']
        self._mutate(accept)
        if getattr(getattr(self,'resource_gate',None),'policy',{}).get('schema')==3:self.resource_gate.flush_feedback()

    def tick(self, *, dispatch=True):
        transport = getattr(self, 'transport', None)
        if transport is not None: transport.poll(timeout_s=0)
        tasks = self._mutate(lambda s: [t['id'] for t in s['tasks'].values() if t['state'] in HELD])
        for ident in tasks:
            self.refresh(ident)
            task = self._mutate(lambda s: dict(self._task(s, ident)))
            # Waiting for approval and uncertain outcomes retain only the
            # existing hard stop. An interrupt never releases a held slot.
            deadline = task['deadline']
            if task['state'] == 'RUNNING':
                deadline = min(deadline, task.get('idle_deadline', deadline))
            if task['state'] in HELD and deadline <= self.clock() and not task['stop_sent']:
                try: self.cancel(ident, 'deadline:' + ident)
                except PipelineError: pass  # UNKNOWN still holds its slot; never redispatch.
        self.sync_notifications()
        return self._dispatch() if dispatch else {'status': 'RECONCILED'}

    def dispatch(self, name, arguments):
        validate_arguments(name, arguments)
        transport = getattr(self, 'transport', None)
        if transport is not None and name in ('codex_events', 'codex_task_get', 'codex_threads_list'):
            transport.poll(timeout_s=0)
        a = arguments
        if name == 'codex_capabilities': return self.capabilities()
        if name == 'codex_models_list': return self.models_list(**a)
        if name == 'codex_thread_start': return self.start(**a)
        if name in ('codex_chat_store', 'codex_task_submit'):
            result = self.store(**a, queue=name == 'codex_task_submit', dispatch_now=name == 'codex_task_submit')
            return self._mutate(lambda s: self._view(self._task(s, result['id']))) if 'id' in result else result
        if name == 'codex_chat_queue': return self.queue(**a)
        if name == 'codex_chat_steer': return self.steer(**a)
        if name == 'codex_task_cancel': return self.cancel(**a)
        if name == 'codex_thread_archive': return self.archive(**a)
        if name == 'codex_task_get': return self.refresh(**a)
        if name == 'codex_threads_list':
            return self._mutate(lambda s:self.listing(s,a))
        if name == 'codex_events':
            return self._mutate(lambda s: {'events': s['events'][a.get('after', 0):a.get('after', 0)+a.get('limit', 20)],
                'latest_cursor': len(s['events'])})
        return self.tick()


def build_pipeline(runtime, project, *, transport_factory=None):
    """Explicit operator activation only. No caller-supplied command or provider."""
    from runtime_scope import require_unmanaged
    require_unmanaged(runtime, project)
    from common_policy import load_project_policy, developer_instructions
    from codex_app_protocol import ProtocolClient, StdioTransport
    from backend_state import load_state
    state, _ = load_state(runtime)
    if state is not None and state['schema'] == 2:
        raise PipelineError('BOOTSTRAP_REQUIRES_PINNED_HOST_GATEWAY')
    path = Path(runtime) / 'codex-pipeline-policy.json'
    _private(path, 16384)
    policy = validate_policy(_json(path.read_bytes()))
    bundle = load_project_policy(project)
    transport = (transport_factory or StdioTransport)()
    client = ProtocolClient(exchange=transport)
    pipeline = Pipeline(runtime, policy, client, instructions=developer_instructions(bundle), policy_sha256=bundle.sha256)
    transport.bind_client(client)
    try:
        transport.start()
        client.initialize()
        pipeline._catalog()  # Verify existing ChatGPT auth; no login/key mutation.
    except BaseException:
        transport.close()
        raise
    pipeline.transport = transport
    return pipeline
