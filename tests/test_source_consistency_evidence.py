from test_custom_api import APIProvider, create


def test_rejected_quality_review_keeps_redacted_blockers_visible_and_cannot_accept_delivery(service):
    class ReviewBlocked(APIProvider):
        def complete(self,stage,schema,context,system):
            if stage=='custom_quality_review':
                return {'ready':False,'requirement_ids':['REQ-01','REQ-02','REQ-03'],
                        'blockers':['State restore arguments are strings. sk-'+'X'*30]},0
            return super().complete(stage,schema,context,system)
    project=create(service,ReviewBlocked())
    run,_=service.queue(project)
    service.execute(run)
    final=service.snapshot(project)
    review=next(e['custom_quality_review'] for e in final['events'] if 'custom_quality_review' in e)
    assert final['state']=='needs_review' and not final['browser_source_review']['reviewed']
    assert review['ready'] is False and review['browser_approval'] is False
    assert review['blockers']==['State restore arguments are strings. [REDACTED]']
    assert not any(f['path'].endswith('_GUIDE.md') for f in final['files'])
