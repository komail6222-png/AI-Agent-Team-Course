from copy import deepcopy

import pytest

from app.custom_api import APIPlan, embed
from app.custom_api import approved_api
from scripts.ui_live_domain_acceptance import DOMAINS, expected_body, preflight
from test_custom_api import proposed


def candidate(domain):
    spec=DOMAINS[domain]
    if domain=='groups':
        fields=[{'name':'people','type':'integer','minimum':1,'maximum':1000},
                {'name':'groups','type':'integer','minimum':1,'maximum':100}]
        response=[{'name':'counts','type':'array'},{'name':'total','type':'integer'}]
    else:
        fields=[{'name':name,'type':'string'} for name in spec['fields']]
        response=[{'name':'days','type':'integer','minimum':0,'nullable':True},
                  {'name':'start_date','type':'string','nullable':True},{'name':'end_date','type':'string','nullable':True}]
    contract={'endpoints':[{'method':'POST','path':spec['route'],'request':fields,'response':response},
                           {'method':'GET','path':'/api/state','response':response}],
              'backend_requirement_ids':['REQ-01','REQ-02'],'browser_requirement_ids':['REQ-03'],
              'cases':[{'method':'GET','path':'/api/state','status':200,'expected':spec['initial'],'requirement_ids':['REQ-02']},
                       {'method':'POST','path':spec['route'],'values':spec['desktop'],'status':201,
                        'expected':spec['desktop_expected'],'requirement_ids':['REQ-01']},
                       {'method':'POST','path':spec['route'],'values':spec['invalid'][0],'status':400,'requirement_ids':['REQ-01']},
                       {'method':'GET','path':'/api/state','status':200,'expected':spec['desktop_expected'],'requirement_ids':['REQ-02']}]}
    plan=embed(APIPlan.model_validate({**proposed().model_dump(),'api_contract':contract})).model_dump()
    return {'state':'completed','approved':True,'browser_source_review':{'reviewed':True},
            'provider':'ollama','custom_api_contract':True,'build_strategy':'custom','repairs':0,
            'agents':[{'name':name} for name in ('Planning','Development','Quality')],
            'quality':[{'attempt':0,'executed':True,'status':'passed'}],'plan':plan}


@pytest.mark.parametrize('domain',DOMAINS)
def test_approved_domain_preserves_route_success_status(domain):
    assert preflight(candidate(domain),{'provider':'ollama','execution_mode':'local_model'},domain)==201


@pytest.mark.parametrize('domain',DOMAINS)
@pytest.mark.parametrize('change',[{'state':'needs_review'},{'approved':False},{'provider':'mock'},
    {'browser_source_review':{'reviewed':False}},{'custom_api_contract':False},
    {'quality':[{'attempt':0,'executed':False,'status':'passed'}]},{'agents':[{'name':'Planning'}]}])
def test_incomplete_wrong_or_unreviewed_source_is_rejected_before_browser_actions(domain,change):
    with pytest.raises(ValueError):
        preflight({**candidate(domain),**deepcopy(change)},{'provider':'ollama','execution_mode':'local_model'},domain)


@pytest.mark.parametrize('domain',DOMAINS)
def test_cloud_or_other_domain_is_never_relabelled_as_live_acceptance(domain):
    with pytest.raises(ValueError,match='local Ollama'):
        preflight(candidate(domain),{'provider':'openai','execution_mode':'cloud'},domain)
    other='dates' if domain=='groups' else 'groups'
    with pytest.raises(ValueError,match='contract differs'):
        preflight(candidate(domain),{'provider':'ollama','execution_mode':'local_model'},other)


def test_wrong_business_answer_is_not_accepted_as_a_response_subset():
    with pytest.raises(AssertionError):
        expected_body({'counts':[6,6,5,5],'total':22},DOMAINS['groups']['desktop_expected'])
    with pytest.raises(AssertionError):
        expected_body({'days':1,'start_date':'2024-02-28','end_date':'2024-03-01'},DOMAINS['dates']['desktop_expected'])
    with pytest.raises(AssertionError):
        expected_body({},DOMAINS['dates']['initial'])


def test_drifted_integer_bounds_block_acceptance_before_preview_creation():
    snapshot=candidate('groups')
    api=approved_api(snapshot['plan'])
    api.endpoints[0].request[0].maximum=2000
    snapshot['plan']=embed(APIPlan.model_validate({**snapshot['plan'],'api_contract':api.model_dump()})).model_dump()
    with pytest.raises(ValueError,match='integer input bounds'):
        preflight(snapshot,{'provider':'ollama','execution_mode':'local_model'},'groups')
