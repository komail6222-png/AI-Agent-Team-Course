from copy import deepcopy

from app.backend_engineering import brief
from app.custom_api import approved_api, embed
from app.custom_v2 import generate_piece
from tests.test_custom_api import api, proposed
from tests.test_custom_web import DOMAIN


def test_initial_read_handoff_never_treats_saved_results_as_initial_defaults():
    contract=api()
    original=deepcopy(contract.model_dump())
    handoff=brief(contract)
    assert handoff['initial_read_examples']==[
        {'path':'/api/state','values':{},'status':200,'expected':{'last':None}}]
    handoff['initial_read_examples'][0]['expected']['last']=99
    assert contract.model_dump()==original
    contract.cases=contract.cases[1:]
    assert brief(contract)['initial_read_examples']==[]  # No inferred initial read after the first write.


def test_backend_generation_and_repair_receive_runtime_contract_without_changing_accepted_artifacts():
    plan=embed(proposed()).model_dump()
    original=deepcopy(plan)
    seen=[]
    def call(agent,stage,schema,task,prompt):
        seen.append(task)
        assert agent=='Development' and task['backend_engineering']['initial_state']=={}
        assert 'datetime.date/datetime' in prompt and '.isoformat()' in prompt
        assert 'before mutating state' in prompt and 'not omitted' in prompt
        return schema.model_validate({'path':'domain.py','content':DOMAIN})
    for attempt in (0,1):
        files=[]
        generate_piece(call,{'plan':plan,'repair_attempt':attempt},files,'domain.py',approved_api(plan))
        assert files[0].content==DOMAIN
    assert plan==original and len(seen)==2


def test_undeclared_input_key_correction_receives_approved_keys_by_route():
    plan=embed(proposed()).model_dump()
    attempts=[]

    def call(agent,stage,schema,task,prompt):
        attempts.append(stage)
        if stage=='custom_source':
            content=DOMAIN.replace("values['amount']", "values['price']")
        else:
            assert task['source_policy_finding'].startswith('Domain reads an undeclared API request key')
            assert task['backend_engineering']['routes']==[
                {'method':'POST','path':'/api/scale','request_keys':['amount','factor']},
                {'method':'GET','path':'/api/state','request_keys':[]},
            ]
            content=DOMAIN
        return schema.model_validate({'path':'domain.py','content':content})

    files=[]
    generate_piece(call,{'plan':plan},files,'domain.py',approved_api(plan))
    assert attempts==['custom_source','custom_source_correction']
    assert files[0].content==DOMAIN
