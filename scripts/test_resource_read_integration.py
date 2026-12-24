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


# Added 2026-11-15: public rejected-read behavior under shared resource grants.
# Modified 2026-12-24: verify interrupted history and late approvals against the grant ledger.

"""Real pipeline/protocol with synthetic native peer and temporary shared ledger."""
from contextlib import closing
import copy
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'scripts'),str(ROOT/'runtime/private_codex/src')]
import test_resource_pipeline as resource
from codex_pipeline import PipelineError
from resource_admission import Ledger


def setUpModule():
    global GUARDS
    GUARDS=[patch(name,side_effect=AssertionError('No external effect in integration fixtures'))
        for name in ('subprocess.Popen','socket.socket.bind','socket.socket.connect','threading.Thread.start')]
    for guard in GUARDS:guard.start()


def tearDownModule():
    for guard in reversed(GUARDS):guard.stop()


class ResourceReadIntegration(unittest.TestCase):
    def setUp(self):
        self.f=resource.ResourceGateway();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.thread=self.f.start('integrated-thread');self.task=self.f.submit(self.thread,'integrated-task')['id']
        state=self.state()
        self.remote=state['threads'][self.thread]['remote_id']
        self.grant=state['tasks'][self.task]['resource_token']
        self.assertEqual(len(self.f.held()),2)

    def state(self):return self.f.gateway.pipeline._mutate(lambda s:copy.deepcopy(s))

    def completion(self,status='completed'):
        turn=self.f.peer.threads[self.remote]['turns'][-1]
        turn.update(status=status,items=[])
        self.f.gateway.protocol.receive({'method':'turn/completed','params':{'threadId':self.remote,'turn':copy.deepcopy(turn)}})

    def rejecting(self,during,*,lost=False):
        transport=self.f.transports[-1];original=transport.peer;self.blocked=True;fired=False
        def exchange(request,timeout):
            nonlocal fired
            if request['method']=='thread/read' and self.blocked:
                if not fired:fired=True;during()
                if lost:raise OSError('Synthetic lost correlated read')
                return {'id':request['id'],'error':{'code':-32601,'message':'Synthetic rejected read'}}
            return original(request,timeout)
        transport.peer=exchange

    def assert_once(self):self.assertEqual(self.f.peer.count('turn/start'),1)

    def assert_grant(self,phase,releases):
        with closing(Ledger(self.f.policy)) as ledger:
            rows=ledger.db.execute('SELECT token,phase FROM reservations WHERE task=?',(self.task,)).fetchall()
            self.assertEqual([tuple(row) for row in rows],[(self.grant,phase)])
            count=ledger.db.execute("""SELECT COUNT(*) FROM resource_reconciliations
                WHERE token=? AND json_extract(evidence,'$.kind')='pipeline_terminal'
                AND json_extract(evidence,'$.task')=?""",(self.grant,self.task)).fetchone()[0]
            self.assertEqual(count,releases)
            self.assertIn(self.f.parent,[row['token'] for row in ledger.held()])

    def assert_active(self,expected):
        state=self.state()
        task=state['tasks'][self.task]
        self.assertEqual(task['state'],expected)
        self.assertEqual(task['resource_token'],self.grant)
        self.assertIs(task['stop_sent'],expected=='STOP_REQUESTED')
        self.assertEqual(state['threads'][self.thread]['active_task'],self.task)
        self.assertEqual(self.f.gateway.pipeline.capacity(state)['held_tasks'],1)
        self.assertNotIn('approval_waiting',[event['kind'] for event in state['events']])
        self.assert_grant('HELD',0)
        self.assert_once()
        self.assertEqual(self.f.peer.count('turn/interrupt'),int(task['stop_sent']))

    def stop(self):
        result=self.f.gateway.pipeline.cancel(self.task,'first-stop')
        self.assertEqual(result,{'status':'STOP_REQUESTED','stop_confirmed':False})

    def assert_stop_retained(self):
        self.assert_active('STOP_REQUESTED')
        with self.assertRaisesRegex(PipelineError,'STOP_ALREADY_REQUESTED'):
            self.f.gateway.pipeline.cancel(self.task,'another-stop')
        self.assertEqual(self.f.peer.count('turn/interrupt'),1)

    def assert_history_state(self,expected):
        reads=self.f.peer.count('thread/read')
        result=self.f.gateway.pipeline.refresh(self.task)
        self.assertEqual(self.f.peer.count('thread/read'),reads+1)
        self.assertNotIn('reconciliation',result)
        self.assertEqual(result['state'],expected)

    def check_interrupted_history(self,expected):
        pipeline=self.f.gateway.pipeline
        turn=self.f.peer.threads[self.remote]['turns'][-1]
        turn['status']='interrupted'
        for fields in ({},{'completedAt':None},{'completedAt':True}):
            with self.subTest(fields=fields):
                turn.update(fields)
                self.assert_history_state(expected)
                self.f.gateway.resource_gate.reap()
                self.assert_active(expected)
        turn['completedAt']=1010
        for _ in range(2):
            self.assertEqual(pipeline.refresh(self.task)['state'],'CANCELLED')
            self.f.gateway.resource_gate.reap()
            state=self.state()
            self.assertIsNone(state['threads'][self.thread]['active_task'])
            self.assertEqual(pipeline.capacity(state)['held_tasks'],0)
            self.assert_grant('RELEASED',1)
            self.assert_once()
            self.assertEqual(self.f.peer.count('turn/interrupt'),int(expected=='STOP_REQUESTED'))

    def test_running_holds_grant_until_dated_interrupted_history(self):
        self.check_interrupted_history('RUNNING')

    def test_stop_requested_holds_grant_until_dated_interrupted_history(self):
        self.stop()
        self.check_interrupted_history('STOP_REQUESTED')

    def test_late_approval_request_cannot_reverse_stop_or_repeat_interrupt(self):
        self.stop()
        turn=self.f.peer.threads[self.remote]['turns'][-1]
        self.f.gateway.protocol.receive({'id':'late-approval','method':'item/commandExecution/requestApproval',
            'params':{'threadId':self.remote,'turnId':turn['id']}})
        self.assert_stop_retained()

    def test_late_approval_history_cannot_reverse_stop_or_repeat_interrupt(self):
        self.stop()
        self.f.peer.threads[self.remote]['status']['activeFlags']=['waitingOnApproval']
        self.assert_history_state('STOP_REQUESTED')
        self.assert_stop_retained()

    def test_current_completion_does_not_release_provider_grant_without_exact_history(self):
        self.rejecting(self.completion)
        result=self.f.gateway.pipeline.refresh(self.task)
        self.assertEqual(result['state'],'COMPLETED');self.assertEqual(result['reconciliation'],'UNKNOWN')
        self.f.gateway.resource_gate.reap();self.assertEqual(len(self.f.held()),2)
        self.blocked=False;self.f.gateway.resource_gate.reap()
        self.assertEqual([row['token'] for row in self.f.held()],[self.f.parent]);self.assert_once()
        self.assertNotIn('resource_token',json.dumps(result));self.assertNotIn('resource_binding',json.dumps(result))

    def test_current_interruption_keeps_grant_until_exact_interrupted_turn(self):
        self.rejecting(lambda:self.completion('interrupted'))
        result=self.f.gateway.pipeline.refresh(self.task)
        self.assertEqual(result['state'],'CANCELLED');self.f.gateway.resource_gate.reap()
        self.assertEqual(len(self.f.held()),2)
        self.blocked=False;self.f.gateway.resource_gate.reap()
        self.assertEqual(len(self.f.held()),2);self.assert_once()
        self.f.peer.threads[self.remote]['turns'][-1]['completedAt']=1010
        self.f.gateway.resource_gate.reap()
        self.assertEqual(len(self.f.held()),1);self.assert_once()

    def test_changed_account_after_interleaved_completion_cannot_release_grant(self):
        self.rejecting(self.completion);self.f.gateway.pipeline.refresh(self.task);self.blocked=False
        original=self.f.account
        self.f.account={'account':{'type':'chatgpt','email':'other@example.test','planType':'synthetic'}}
        self.f.gateway.resource_gate.reap();self.assertEqual(len(self.f.held()),2)
        self.f.account=original;self.f.gateway.resource_gate.reap()
        self.assertEqual(len(self.f.held()),1);self.assert_once()

    def test_lost_read_keeps_failed_gateway_and_resource_uncertainty_without_replay(self):
        self.rejecting(self.completion,lost=True)
        result=self.f.gateway.pipeline.refresh(self.task)
        self.assertEqual(result['state'],'COMPLETED');self.assertTrue(self.f.gateway.failed)
        self.f.gateway.resource_gate.reap();self.assertEqual(len(self.f.held()),2);self.assert_once()

    def test_interleaved_approval_stays_held_and_never_becomes_reclaimable_history(self):
        def approval():
            turn=self.state()['tasks'][self.task]['remote_turn']
            self.f.gateway.protocol.receive({'id':'approval','method':'item/commandExecution/requestApproval',
                'params':{'threadId':self.remote,'turnId':turn}})
        self.rejecting(approval);result=self.f.gateway.pipeline.refresh(self.task)
        self.assertEqual(result['state'],'WAITING_APPROVAL');self.f.gateway.resource_gate.reap()
        self.assertEqual(len(self.f.held()),2);self.assert_once()


if __name__=='__main__':unittest.main()
