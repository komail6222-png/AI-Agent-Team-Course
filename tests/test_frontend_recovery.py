from types import SimpleNamespace

import pytest
from sqlalchemy import delete, select

from app.db import Approval, Artifact, Event
from app.service import Conflict
from app.providers import ProviderError
from conftest import SimulatedSandbox
from test_custom_api import APIProvider, SOURCES, create


class FrontendFailure(APIProvider):
    broken=True

    def complete(self,stage,schema,context,system):
        if self.broken and stage in {'custom_source','custom_source_correction'} and context.get('target_file')=='static/app.js':
            self.stages.append((stage,context['target_file']))
            return {'path':'static/app.js','content':SOURCES['static/app.js']+'\nresult.innerHTML="unsafe";'},0
        return super().complete(stage,schema,context,system)


def test_transport_failure_retains_screened_partial_frontend_and_can_resume_without_backend_rewrite(service):
    class TransportFailure(APIProvider):
        broken=True
        def complete(self,stage,schema,context,system):
            if self.broken and context.get('target_file')=='static/app.js':
                raise ProviderError('Source transport failed; no JavaScript accepted')
            return super().complete(stage,schema,context,system)
    provider=TransportFailure()
    project=create(service,provider)
    run,_=service.queue(project)
    service.execute(run)
    snapshot=service.snapshot(project)
    assert snapshot['state']=='needs_review' and snapshot['frontend_recovery']['retryable']
    retained=next(event['rejected_source'] for event in snapshot['events'] if 'rejected_source' in event)
    assert {'static/index.html','static/style.css'}<={f['path'] for f in retained['files']}
    assert 'static/app.js' not in {f['path'] for f in retained['files']}
    assert not retained['executable'] and not retained['exported'] and not snapshot['files']
    oracle=service.store.read(run,300,'tests/test_app.py')
    provider.broken=False
    service.queue_frontend(project,request(snapshot))
    service.execute(run)
    assert service.snapshot(project)['state']=='completed'
    assert service.sandbox.calls==2 and service.store.read(run,300,'tests/test_app.py')==oracle


def test_legacy_transport_failure_without_retained_drafts_can_resume_only_from_verified_phase(service):
    provider,project,run,snapshot=failed_frontend(service)
    with service.sessions.begin() as db:
        for event in db.scalars(select(Event).where(Event.run_id==run)):
            if 'rejected_source' in event.output:
                db.delete(event)
    assert service.snapshot(project)['frontend_recovery']['retryable']
    provider.broken=False
    service.queue_frontend(project,request(snapshot))
    service.execute(run)
    final=service.snapshot(project)
    assert final['state']=='completed' and not final['browser_source_review']['reviewed']
    assert service.sandbox.calls==2 and final['repairs']==0


def failed_frontend(service):
    provider=FrontendFailure()
    project=create(service,provider)
    run,_=service.queue(project)
    service.execute(run)
    snapshot=service.snapshot(project)
    assert snapshot['state']=='needs_review' and snapshot['repairs']==0 and not snapshot['files']
    assert snapshot['backend_quality'][-1]['status']=='passed'
    assert snapshot['frontend_recovery']['retryable'] is True
    return provider,project,run,snapshot


def request(snapshot):
    return SimpleNamespace(run_id=snapshot['run_id'],version=snapshot['plan_version'],
                           digest=snapshot['plan_digest'],review_note='Engineering review of frontend source failure; not browser acceptance.')


def test_explicit_frontend_retry_reuses_passed_backend_and_frozen_oracle_then_full_acceptance(service):
    provider,project,run,snapshot=failed_frontend(service)
    frozen={r['path']:service.store.read(run,300,r['path']) for r in snapshot['backend_quality'][-1]['files']}
    provider.broken=False
    assert service.queue_frontend(project,request(snapshot))==(run,True)
    service.execute(run)
    final=service.snapshot(project)
    assert final['state']=='completed' and final['run_id']==run and final['repairs']==0,final['error']
    assert len(final['backend_quality'])==1 and service.sandbox.calls==2
    assert sum(stage=='custom_backend_tests' for stage,path in provider.stages)==1
    assert sum(stage=='custom_source' and path=='domain.py' for stage,path in provider.stages)==1
    assert all(service.store.read(run,0,path)==content for path,content in frozen.items())
    assert final['quality'][-1]['executed'] and final['quality'][-1]['status']=='passed'
    assert not final['browser_source_review']['reviewed']


def test_explicit_frontend_review_reaches_development_as_redacted_diagnostics_only(service):
    provider,project,run,snapshot=failed_frontend(service)
    provider.broken=False
    reviewed=request(snapshot)
    reviewed.review_note='Use real GET restoration and an output DOM element. sk-'+'X'*30
    captured=[]
    def guard(stage,context):
        if stage=='custom_source':
            assert context['target_file'].startswith('static/')
            evidence=context['frontend_recovery_review']
            assert evidence['scope']=='diagnostic_only_not_requirement_changes'
            assert evidence['review_note']=='Use real GET restoration and an output DOM element. [REDACTED]'
            captured.append(context['target_file'])
    provider.guard=guard
    service.queue_frontend(project,reviewed)
    service.execute(run)
    final=service.snapshot(project)
    assert final['state']=='completed' and len(captured)==3,final['error']
    assert final['plan_digest']==snapshot['plan_digest'] and final['repairs']==0
    assert not final['browser_source_review']['reviewed']


@pytest.mark.parametrize('field,value',[('run_id','stale-run'),('version',999),('digest','0'*64)])
def test_frontend_retry_rejects_stale_request_without_calls(service,field,value):
    provider,project,run,snapshot=failed_frontend(service)
    revision=request(snapshot)
    setattr(revision,field,value)
    before=list(provider.stages)
    with pytest.raises(Conflict,match='matching approved'):
        service.queue_frontend(project,revision)
    assert provider.stages==before


@pytest.mark.parametrize('damage',['domain','tests','api','unexecuted','failed','missing_approval','missing_frontend','final_source'])
def test_frontend_retry_rejects_unverified_or_incompatible_evidence(service,damage):
    provider,project,run,snapshot=failed_frontend(service)
    if damage in {'domain','tests','api'}:
        path={'domain':'domain.py','tests':'tests/test_app.py','api':'API_CONTRACT.json'}[damage]
        (service.store.directory(run,300)/path).write_text('changed',encoding='utf-8')
    else:
        with service.sessions.begin() as db:
            if damage=='missing_approval':
                db.execute(delete(Approval).where(Approval.project_id==project))
            elif damage=='final_source':
                db.add(Artifact(run_id=run,attempt=0,path='domain.py',sha256='0'*64,size=1))
            else:
                for event in db.scalars(select(Event).where(Event.run_id==run)):
                    if damage=='missing_frontend' and ('rejected_source' in event.output or
                            event.message=='Backend checks passed; generating UI against the approved API.'):
                        db.delete(event)
                    elif 'backend_quality' in event.output:
                        check=dict(event.output['backend_quality'])
                        if damage=='unexecuted':
                            check['executed']=False
                        elif damage=='failed':
                            check['status']='failed'
                        event.output={'backend_quality':check}
    before=list(provider.stages)
    with pytest.raises((Conflict,ValueError,OSError)):
        service.queue_frontend(project,request(snapshot))
    assert provider.stages==before


def test_frontend_retry_is_bounded_to_one_explicit_request(service):
    provider,project,run,snapshot=failed_frontend(service)
    service.queue_frontend(project,request(snapshot))
    service.execute(run)
    again=service.snapshot(project)
    assert again['state']=='needs_review' and again['repairs']==0
    assert again['frontend_recovery']['retryable'] is False
    with pytest.raises(Conflict,match='already used'):
        service.queue_frontend(project,request(again))


def test_frontend_checkpoint_revalidated_after_queue_before_inference(service):
    provider,project,run,snapshot=failed_frontend(service)
    service.queue_frontend(project,request(snapshot))
    before=list(provider.stages)
    (service.store.directory(run,300)/'tests/test_app.py').write_text('# changed',encoding='utf-8')
    service.execute(run)
    assert service.snapshot(project)['state']=='needs_review'
    assert provider.stages==before


def test_frontend_retry_preserves_exhausted_repair_counter_but_can_complete_passing_source(service):
    provider=FrontendFailure()
    service.sandbox=SimulatedSandbox(['failed','failed','passed','passed'])
    project=create(service,provider)
    run,_=service.queue(project)
    service.execute(run)
    snapshot=service.snapshot(project)
    assert snapshot['state']=='needs_review' and snapshot['repairs']==2,snapshot['error']
    provider.broken=False
    service.queue_frontend(project,request(snapshot))
    service.execute(run)
    final=service.snapshot(project)
    assert final['state']=='completed' and final['repairs']==2,final['error']
    assert service.sandbox.calls==4


def test_frontend_retry_does_not_consume_its_request_when_sandbox_unavailable(service,monkeypatch):
    provider,project,run,snapshot=failed_frontend(service)
    before=list(provider.stages)
    monkeypatch.setattr(service.sandbox,'readiness',lambda:(False,'Unavailable test double'))
    with pytest.raises(Conflict,match='Restore the isolated Docker'):
        service.queue_frontend(project,request(snapshot))
    assert provider.stages==before and service.snapshot(project)['frontend_recovery']['retryable'] is True


def test_failed_frontend_retry_retains_separate_quarantine_without_overwriting_old_draft(service,monkeypatch):
    provider,project,run,snapshot=failed_frontend(service)
    old=next(event['rejected_source'] for event in snapshot['events'] if 'rejected_source' in event)
    assert old['checkpoint_attempt']==200 and old['files']
    original={record['path']:service.store.read(run,200,record['path'],expected_sha256=record['sha256'])
              for record in old['files']}
    oracle=service.store.read(run,300,'tests/test_app.py')
    complete=provider.complete
    invalid_html=SOURCES['static/index.html'].replace('<head>','<head><style>body{color:red}</style>')
    def rejected_html(stage,schema,context,system):
        if stage in {'custom_source','custom_source_correction'} and context.get('target_file')=='static/index.html':
            return {'path':'static/index.html','content':invalid_html},0
        return complete(stage,schema,context,system)
    monkeypatch.setattr(provider,'complete',rejected_html)
    service.queue_frontend(project,request(snapshot))
    service.execute(run)
    final=service.snapshot(project)
    retained=[event['rejected_source'] for event in final['events'] if 'rejected_source' in event]
    assert [item['checkpoint_attempt'] for item in retained]==[200,210]
    assert all(item['files'] and item['executable'] is False and item['exported'] is False for item in retained)
    assert all(service.store.read(run,200,path)==content for path,content in original.items())
    assert service.store.read(run,210,'static/index.html')==invalid_html
    assert service.store.read(run,300,'tests/test_app.py')==oracle
    assert final['state']=='needs_review' and final['repairs']==0 and not final['files']
    with service.sessions() as db:
        assert list(db.scalars(select(Artifact).where(Artifact.run_id==run)))==[]
    with pytest.raises(Conflict,match='already used'):
        service.queue_frontend(project,request(final))
