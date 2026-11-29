import io
import json
import zipfile

import pytest

from app.custom_api import MARKER as API_MARKER
from app.frontend_views import MARKER
from app.custom_v2 import validate_v2
from app.providers import ProviderError
from app.schemas import SourceFile
from test_custom_api import APIProvider, create, proposed
from test_frontend_views import copy_spec, markup


class ViewProvider(APIProvider):
    def complete(self,stage,schema,context,system):
        if stage=='planning':
            plan=proposed().model_dump()
            plan['design']+='\n'+MARKER
            return plan,0
        if stage=='custom_source' and context.get('target_file')=='static/index.html':
            self.stages.append((stage,context['target_file']))
            return {'path':'static/index.html','content':markup()},0
        if stage=='custom_frontend_views':
            self.stages.append((stage,None))
            return copy_spec(),0
        return super().complete(stage,schema,context,system)


def test_typed_generation_preserves_backend_checkpoint_and_exports_truthful_guides(service):
    provider=ViewProvider()
    project=create(service,provider)
    run,_=service.queue(project)
    service.execute(run)
    final=service.snapshot(project)
    assert final['state']=='completed',final['error']
    assert service.sandbox.calls==2 and final['repairs']==0
    assert not final['browser_source_review']['reviewed']
    assert ('custom_frontend_views',None) in provider.stages
    assert ('custom_source','static/app.js') not in provider.stages
    for path in ('domain.py','tests/test_app.py','tests/test_api_contract.py','CUSTOM_BUILD.json'):
        assert service.store.read(run,300,path)==service.store.read(run,0,path)
    proof=next(e['frontend_interaction'] for e in final['events'] if 'frontend_interaction' in e)
    assert proof['interaction_generation']=='typed_runtime_compiled' and not proof['browser_executed']
    with zipfile.ZipFile(io.BytesIO(service.download(project))) as archive:
        assert 'reviewed interaction runtime' in archive.read('DEVELOPER_GUIDE.md').decode()
        assert json.loads(archive.read('CUSTOM_BUILD.json'))['frontend_interaction']['generation']=='typed_runtime_compiled'
        files=[SourceFile(path=f['path'],content=archive.read(f['path']).decode()) for f in final['files'] if f['attempt']==0]
    changed={**final['plan'],'design':final['plan']['design'].replace('\n'+MARKER,'')}
    assert API_MARKER in changed['design']
    with pytest.raises(ProviderError,match='contract mismatch'):
        validate_v2(files,changed)
