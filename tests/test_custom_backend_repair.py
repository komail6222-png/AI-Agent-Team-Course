from copy import deepcopy

import pytest

from app.custom_api import approved_api, embed
from app.custom_v2 import generate_piece
from app.custom_web import FILE_HINTS, RejectedSource
from app.schemas import SourceFile
from test_custom_api import proposed
from test_custom_web import DOMAIN, TESTS


BROKEN=DOMAIN.replace("state['last'] = result", "state = {'last': result}")


def repair_context():
    return {'plan':embed(proposed()).model_dump(),'repair_attempt':1,
            'quality':{'status':'failed','executed':True,'log':'GET returns null after a successful POST'},
            'current_files':[{'path':'domain.py','content':BROKEN},
                             {'path':'tests/test_app.py','content':TESTS}]}


def test_unchanged_backend_repair_enters_existing_one_source_correction_and_preserves_oracle():
    context=repair_context()
    original=deepcopy(context)
    calls=[]
    def call(agent,stage,schema,task,prompt):
        calls.append(stage)
        assert 'REPAIR:' in prompt and 'all independent/approved test bytes' in prompt
        assert 'original mutable state dictionary' in prompt
        if stage=='custom_source_correction':
            assert 'byte-identical domain source' in task['source_policy_finding']
            assert task['previous_file']==original['current_files'][0]
        return schema.model_validate({'path':'domain.py','content':BROKEN if len(calls)==1 else DOMAIN})
    files=[]
    generate_piece(call,context,files,'domain.py',approved_api(context['plan']))
    assert calls==['custom_source','custom_source_correction']
    assert files==[SourceFile(path='domain.py',content=DOMAIN)]
    assert context['repair_attempt']==1 and context['current_files']==original['current_files']
    assert context['quality']==original['quality'] and context['_source_correction_used'] is True


@pytest.mark.parametrize('already_corrected',[False,True])
def test_repeated_identical_backend_repair_is_rejected_without_extra_repair_cycles(already_corrected):
    context=repair_context()
    context['_source_correction_used']=already_corrected
    original=deepcopy(context['current_files'])
    calls=[]
    def call(agent,stage,schema,task,prompt):
        calls.append(stage)
        return schema.model_validate({'path':'domain.py','content':BROKEN})
    files=[]
    with pytest.raises(RejectedSource,match='byte-identical') as error:
        generate_piece(call,context,files,'domain.py',approved_api(context['plan']))
    assert len(calls)==(1 if already_corrected else 2)
    assert files==[] and context['repair_attempt']==1
    assert context['current_files']==original
    assert error.value.files[-1].content==BROKEN


@pytest.mark.parametrize('scenario',['first_generation','passed_quality','frontend_failure','no_previous'])
def test_identity_guard_does_not_reject_unaffected_or_nonrepair_source(scenario):
    context=repair_context()
    if scenario=='first_generation':
        context['repair_attempt']=0
    elif scenario=='passed_quality':
        context['quality']['status']='passed'
    elif scenario=='frontend_failure':
        context['current_files'].append({'path':'static/index.html','content':'Existing browser source'})
    else:
        context['current_files']=[]
    calls=[]
    def call(agent,stage,schema,task,prompt):
        calls.append(stage)
        return schema.model_validate({'path':'domain.py','content':BROKEN})
    files=[]
    generate_piece(call,context,files,'domain.py',approved_api(context['plan']))
    assert calls==['custom_source'] and files[0].content==BROKEN


def test_domain_hint_explains_response_is_separate_from_persisted_state():
    assert 'original mutable state dictionary' in FILE_HINTS['domain.py']
    assert 'Rebinding state or returning a new dictionary' in FILE_HINTS['domain.py']
