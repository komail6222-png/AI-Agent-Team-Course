import pytest

from test_custom_api import APIProvider, create


@pytest.mark.parametrize('actual_defect',[False,True])
@pytest.mark.parametrize('duplicate_checklist',[False,True])
def test_pending_browser_checks_are_separate_from_consistency_defects_and_never_approve_source(service,actual_defect,duplicate_checklist):
    class Review(APIProvider):
        def complete(self,stage,schema,context,system):
            if stage=='custom_quality_review':
                assert 'not blockers merely because' in system
                checklist=['REQ-03 keyboard and mobile layout; not executed']
                blockers=['Actual source/API mismatch'] if actual_defect else []
                if duplicate_checklist:
                    blockers.append('Pending browser checks: '+', '.join(checklist))
                return {'ready':not blockers,'requirement_ids':['REQ-01','REQ-02','REQ-03'],
                        'blockers':blockers,'pending_browser_checks':checklist},0
            return super().complete(stage,schema,context,system)
    project=create(service,Review())
    run,_=service.queue(project)
    service.execute(run)
    final=service.snapshot(project)
    assert final['state']==('needs_review' if actual_defect else 'completed'),final['error']
    review=next(e['custom_quality_review'] for e in final['events'] if 'custom_quality_review' in e)
    assert review['pending_browser_checks']==['REQ-03 keyboard and mobile layout; not executed']
    assert review['blockers']==(['Actual source/API mismatch'] if actual_defect else [])
    assert review.get('pending_checklist_deduplicated',False)==duplicate_checklist
    assert not review['browser_approval'] and not final['browser_source_review']['reviewed']
