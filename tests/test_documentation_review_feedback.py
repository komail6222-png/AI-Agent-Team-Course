from test_custom_api import APIProvider, create


def test_documentation_retry_receives_prior_redacted_blockers_without_regenerating_tested_source(service):
    class GuideReview(APIProvider):
        blocked=True
        captured=[]
        def complete(self,stage,schema,context,system):
            if stage=='custom_quality_review' and self.blocked:
                return {'ready':False,'requirement_ids':['REQ-01','REQ-02','REQ-03'],
                        'blockers':['Explain the approved input limits. sk-'+'X'*30]},0
            if not self.blocked and stage in {'documentation','custom_quality_review'}:
                assert context['previous_consistency_review']['blockers']==[
                    'Explain the approved input limits. [REDACTED]']
                assert 'do not invent a source fix' in system
                checkpoint = context['tested_checkpoint']
                assert checkpoint['source_digest'] == failed['browser_source_review']['digest']
                assert checkpoint['status'] == 'passed' and checkpoint['executed']
                assert checkpoint['scope'] == 'backend_and_static_source' and not checkpoint['browser_executed']
                self.captured.append((stage, context['backend_test_suites'], system, context.get('final_guides')))
            return super().complete(stage,schema,context,system)
    provider=GuideReview()
    project=create(service,provider)
    run,_=service.queue(project)
    service.execute(run)
    failed=service.snapshot(project)
    assert failed['state']=='needs_review' and failed['quality'][-1]['status']=='passed'
    before={f['path']:f['sha256'] for f in failed['files']}
    source_calls=sum(stage=='custom_source' for stage,path in provider.stages)
    provider.blocked=False
    service.queue_documentation(project)
    service._job(run,False,documentation=True)
    final=service.snapshot(project)
    assert final['state']=='completed',final['error']
    assert [stage for stage, *_ in provider.captured]==['documentation','custom_quality_review']
    for stage, suites, system, guides in provider.captured:
        assert [(suite['file'],suite['case_count']) for suite in suites]==[
            ('tests/test_api_contract.py',5),('tests/test_app.py',None)]
        assert 'Their case counts can differ' in system
        if stage=='custom_quality_review':
            assert 'pytest tests/test_api_contract.py tests/test_app.py -q' in guides['developer_guide']
    assert before=={f['path']:f['sha256'] for f in final['files'] if f['attempt']==0}
    assert sum(stage=='custom_source' for stage,path in provider.stages)==source_calls
    assert final['repairs']==0 and not final['browser_source_review']['reviewed']
