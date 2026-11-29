from copy import deepcopy

import pytest

from app.custom_api import APIPlan, embed
from scripts.ui_live_custom_acceptance import preflight
from test_ratiolab_acceptance import PLAN


def candidate():
    plan=deepcopy(PLAN)
    renamed={'name':'ingredient','amount':'quantity','from_servings':'original_servings',
             'to_servings':'target_servings','result':'scaled_quantity'}
    for endpoint in plan['api_contract']['endpoints']:
        for field in [*endpoint.get('request',[]),*endpoint['response']]:
            field['name']=renamed.get(field['name'],field['name'])
    for case in plan['api_contract']['cases']:
        for key in ('values','expected'):
            if key in case:
                case[key]={renamed.get(name,name):value for name,value in case[key].items()}
    return {'state':'completed','approved':True,'provider':'ollama','build_strategy':'custom',
            'custom_api_contract':True,'browser_source_review':{'reviewed':True},
            'agents':[{'name':name} for name in ('Planning','Development','Quality')],
            'quality':[{'attempt':0,'status':'passed','executed':True}],'repairs':0,
            'plan':embed(APIPlan.model_validate(plan)).model_dump()}


def test_local_completed_reviewed_candidate_preserves_approved_success_status():
    assert preflight(candidate(),{'provider':'ollama','execution_mode':'local_model'})==200


@pytest.mark.parametrize('change',[{'state':'needs_review'},{'approved':False},{'provider':'mock'},
    {'browser_source_review':{'reviewed':False}},{'custom_api_contract':False},
    {'quality':[{'attempt':0,'status':'passed','executed':False}]},{'agents':[{'name':'Planning'}]}])
def test_live_runner_refuses_incomplete_or_wrong_evidence_without_actions(change):
    snapshot={**candidate(),**deepcopy(change)}
    with pytest.raises(ValueError):
        preflight(snapshot,{'provider':'ollama','execution_mode':'local_model'})


def test_live_runner_refuses_cloud_workspace_without_actions():
    with pytest.raises(ValueError,match='actual local'):
        preflight(candidate(),{'provider':'openai','execution_mode':'cloud'})
