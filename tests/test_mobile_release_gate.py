import io
import json
import zipfile

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.schemas import RevisePlan
from app.service import Conflict
from test_custom_api import APIProvider, create


def test_failed_review_does_not_become_mobile_delivery_when_superseded(service):
    class Blocked(APIProvider):
        def complete(self,stage,schema,context,system):
            if stage=='custom_quality_review':
                return {'ready':False,'requirement_ids':['REQ-01','REQ-02','REQ-03'],
                        'blockers':['Generated source still needs review.']},0
            return super().complete(stage,schema,context,system)
    project=create(service,Blocked())
    run,_=service.queue(project)
    service.execute(run)
    assert service.snapshot(project)['state']=='needs_review'
    service.revise(project,RevisePlan(version=1,feedback='Review the remaining source defect.'))
    historical = service.snapshot(project, run)
    assert historical['state'] == 'superseded' and not historical['delivery_ready']
    assert 'delivery' not in historical['progress']['completed']
    with zipfile.ZipFile(io.BytesIO(service.download(project, run))) as download:
        assert not {'RUNNING_SAFELY.md', 'USER_GUIDE.md', 'FRONTEND_REVIEW.json'} & set(download.namelist())
        assert not json.loads(download.read('WORKFLOW_STATUS.json'))['delivery_ready']
    with TestClient(create_app(service.settings, service)) as client:
        preview = client.post(f'/api/projects/{project}/preview', json={'run_id': run})
        assert preview.status_code == 409 and 'final guide checkpoint' in preview.json()['detail']
    with pytest.raises(Conflict,match='complete accepted final guide checkpoint'):
        service.download_mobile(project,run)


def test_completed_historical_delivery_remains_exportable(service):
    project=create(service)
    run,_=service.queue(project)
    service.execute(run)
    assert service.snapshot(project)['state']=='completed'
    service.revise(project,RevisePlan(version=1,feedback='Propose a separate improved design.'))
    assert service.snapshot(project, run)['delivery_ready']
    assert service.download_mobile(project,run).startswith(b'PK')
