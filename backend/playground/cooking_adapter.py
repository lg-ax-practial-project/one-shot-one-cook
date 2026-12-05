"""Development-only Backend simulation, not an operational session store."""
from copy import deepcopy
from datetime import datetime,timedelta,timezone
import json,os
from uuid import uuid4

from agent.entrypoints import start_cooking_session,handle_cooking_event
from agent.cooking.clock import ServerClock
from agent.cooking.schemas import StartInput,CookingState,CookingEvent,CookingResponse,Command
from agent.cooking.validator import (TEST_ENVS,CookingContractError,CookingRejected,fingerprint,
                                     validate_plan,validate_state,validate_proposal)
from agent.cooking.engine import compute_actions


class TestClock:
    __test__=False
    def __init__(self,value=None):self.value=value or datetime.now(timezone.utc)
    def now(self):return self.value
    def advance(self,seconds):
        if type(seconds) is not int or seconds<0:raise CookingContractError('INVALID_TEST_CLOCK')
        self.value+=timedelta(seconds=seconds)


class MockSettingsTransport:
    def send(self,command):
        if command.transport!='MOCK' or command.remote_start:raise CookingContractError('MOCK_COMMAND_ONLY')
        return {'status':'MOCK_RECORDED','command_id':command.command_id}


def allowed():
    if os.getenv('APP_ENV','local') not in TEST_ENVS:raise CookingContractError('TEST_ADAPTER_NOT_ALLOWED')


class CookingTestAdapter:
    def __init__(self,case,*,clock=None,transport=None,image_resolver=None,vision_provider=None):
        allowed()
        self.case=StartInput.model_validate(case).model_dump(mode='json')
        self.test_fixture=self.case['context']['data_origin']=='TEST_FIXTURE'
        if isinstance(clock,TestClock) and not self.test_fixture:raise CookingContractError('TEST_CLOCK_REQUIRES_TEST_FIXTURE')
        self.clock=clock or ServerClock();self.transport=transport or MockSettingsTransport()
        self.state=None;self.receipts={};self.responses={};self.event_hashes={};self.outbox={}
        self.last_event=None;self.last_response=None;self.invocations=0
        self.image_resolver=image_resolver;self.vision_provider=vision_provider  # Server-side injections only.

    def start(self):
        allowed()
        if self.state is not None:raise CookingContractError('SESSION_ALREADY_STARTED')
        response=start_cooking_session(self.case,clock=self.clock,allow_test_fixture=self.test_fixture)
        self.invocations+=1;self.apply(response);return response

    def progress(self,key):
        return next((t for t in (self.state or {}).get('tasks',[]) if t['task_id']==key),None)

    def make_event(self,kind,key=None,**payload):
        if not self.state:raise CookingContractError('SESSION_NOT_STARTED')
        progress=self.progress(key)
        return CookingEvent.model_validate({'event_id':str(uuid4()),'session_id':self.case['session_id'],'type':kind,
            'plan_version':self.state['plan_version'],'task_id':key,
            'task_revision':progress['task_revision'] if progress else None,'payload':payload}).model_dump(mode='json')

    def send(self,kind,key=None,*,trusted=False,**payload):
        return self.send_event(self.make_event(kind,key,**payload),trusted=trusted)

    def send_event(self,event,*,trusted=False):
        allowed()
        event=CookingEvent.model_validate(event).model_dump(mode='json');identity=event['event_id']
        if identity in self.event_hashes and self.event_hashes[identity]!=fingerprint(event):
            response=self._no_effect(event,'EVENT_ID_CONFLICT','REJECTED')
        elif identity in self.responses:
            response=self._no_effect(event,'DUPLICATE_EVENT','DUPLICATE')
        else:
            data={**self.case,'plan_version':self.state['plan_version'],'state':deepcopy(self.state),
                  'event':event,'receipt':deepcopy(self.receipts.get(identity))}
            response=handle_cooking_event(data,clock=self.clock,allow_test_fixture=self.test_fixture,trusted_appliance_event=trusted,
                image_resolver=self.image_resolver,vision_provider=self.vision_provider)
            self.invocations+=1;self.apply(response)
            self.responses[identity]=deepcopy(response);self.event_hashes[identity]=fingerprint(event)
        self.last_event=deepcopy(event);self.last_response=deepcopy(response)
        return response

    def _no_effect(self,event,code,status):
        return CookingResponse(session_id=self.case['session_id'],plan_id=self.case['plan_id'],data_origin=self.case['context']['data_origin'],
            engine=self.last_response.get('engine','graph') if self.last_response else 'graph',expected_plan_version=self.state['plan_version'],
            event_result={'event_id':event['event_id'],'status':status,'code':code,'message':'테스트 Adapter의 멱등성 처리: '+code}).model_dump(mode='json')

    def apply(self,response):
        result=CookingResponse.model_validate(response)
        if result.event_result.status!='ACCEPTED':self.last_response=response;return
        expected=self.state['plan_version'] if self.state else self.case['plan_version']
        if expected!=result.expected_plan_version:raise CookingContractError('TEST_CAS_CONFLICT')
        for key,version in result.expected_task_revisions.items():
            current=self.progress(key)
            if not current or current['task_revision']!=version:raise CookingContractError('TEST_CAS_CONFLICT')
        request=StartInput.model_validate(self.case);policies=validate_plan(request,self.test_fixture)
        state=validate_proposal(request,result.proposed_state,policies,self.clock.now(),result.proposed_commands)
        next_outbox=deepcopy(self.outbox)
        for command in result.proposed_commands:
            if command.command_id in next_outbox:raise CookingContractError('DUPLICATE_TEST_COMMAND')
            next_outbox[command.command_id]={'command':command.model_dump(mode='json'),'delivery':'queued','attempts':0}
        # One local replacement models a transaction, but has no operating DB concurrency guarantee.
        self.state=state.model_dump(mode='json');self.outbox=next_outbox
        if result.receipt:self.receipts[str(result.receipt.event_id)]=result.receipt.model_dump(mode='json')
        self.last_response=result.model_dump(mode='json')

    def dispatch_mock_outbox(self):
        allowed()
        for item in self.outbox.values():
            if item['delivery']=='delivered':continue
            item['attempts']+=1
            self.transport.send(Command.model_validate(item['command']))
            item['delivery']='delivered'

    def view(self):
        if self.state is None:return {'current_actions':[],'pending_approvals':[],'upcoming_steps':[],'completed_steps':[]}
        request=StartInput.model_validate(self.case);policies=validate_plan(request,self.test_fixture)
        return compute_actions(request,CookingState.model_validate(self.state),policies,self.clock.now())

    def serialize(self):
        return json.dumps({'schema_version':'cooking-test-adapter/v1','case':self.case,'state':self.state,'receipts':self.receipts,
            'responses':self.responses,'event_hashes':self.event_hashes,'outbox':self.outbox,'last_event':self.last_event,
            'last_response':self.last_response,'invocations':self.invocations,
            'test_clock':self.clock.now().isoformat() if isinstance(self.clock,TestClock) else None},ensure_ascii=False,sort_keys=True)

    @classmethod
    def restore(cls,text):
        allowed();raw=json.loads(text)
        required={'schema_version','case','state','receipts','responses','event_hashes','outbox','last_event','last_response','invocations','test_clock'}
        if set(raw)!=required or raw['schema_version']!='cooking-test-adapter/v1':raise CookingContractError('INVALID_TEST_SNAPSHOT')
        clock=TestClock(datetime.fromisoformat(raw['test_clock'])) if raw['test_clock'] else ServerClock()
        adapter=cls(raw['case'],clock=clock)
        state=CookingState.model_validate(raw['state']) if raw['state'] else None
        if state:
            request=StartInput.model_validate(adapter.case)
            from types import SimpleNamespace
            candidate=SimpleNamespace(**request.__dict__,state=state)
            candidate.plan_version=state.plan_version
            validate_state(candidate,validate_plan(request,adapter.test_fixture),clock.now())
        for response in raw['responses'].values():CookingResponse.model_validate(response)
        for item in raw['outbox'].values():
            command=Command.model_validate(item['command'])
            if command.session_id!=adapter.case['session_id'] or command.plan_id!=adapter.case['plan_id'] or item['delivery'] not in {'queued','delivered'}:
                raise CookingContractError('INVALID_TEST_SNAPSHOT')
        for name in ['state','receipts','responses','event_hashes','outbox','last_event','last_response','invocations']:
            setattr(adapter,name,deepcopy(raw[name]))
        return adapter
