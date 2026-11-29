"""Opt-in focused Planning stages; the combined protocol and all approved historical plans stay intact."""
from typing import Literal

from pydantic import create_model, Field, model_validator

from app.custom_api import APIPlan, APICase, APIEndpoint, APIField, API_PROMPT, ContractError, CustomAPI, MARKER, embed
from app.custom_web import CONTRACT, plan_findings
from app.prompts import GENERAL_PLANNING
from app.schemas import Plan, StrictModel


def design_schema(plan, *, keyed_partition=False):
    known = {item.id for item in plan.requirements}
    reference = Literal[tuple(sorted(known))]
    case = create_model('KnownRequirementCase', __base__=APICase,
        requirement_ids=(list[reference], Field(min_length=1,max_length=8)))
    endpoint = create_model('ExplicitAPIEndpoint', __base__=APIEndpoint,
        request=(list[APIField],Field(max_length=8,description='Always declare request fields explicitly; use [] for a state GET with no inputs.')))

    class BoundContract(CustomAPI):
        @model_validator(mode='after')
        def complete_partition(self):
            if set(self.backend_requirement_ids+self.browser_requirement_ids) != known:
                raise ContractError('Split every existing requirement ID exactly once between backend and browser targets')
            return self

    contract = create_model('KnownRequirementsAPI', __base__=BoundContract,
        endpoints=(list[endpoint],Field(min_length=1,max_length=4)),
        backend_requirement_ids=(list[reference],Field(min_length=1,max_length=12)),
        browser_requirement_ids=(list[reference],Field(default_factory=list,max_length=12)),
        cases=(list[case],Field(min_length=2,max_length=8)))
    if keyed_partition:
        canonical_contract = contract
        targets = create_model('RequirementTargets', __base__=StrictModel, **{
            key: (Literal['backend', 'browser'], ...) for key in sorted(known)
        })

        class KeyedContract(StrictModel):
            @model_validator(mode='before')
            @classmethod
            def legacy_partition(cls, data):
                if isinstance(data, dict) and 'requirement_targets' not in data:
                    # Existing deterministic providers may still return the canonical contract.
                    validated = canonical_contract.model_validate(data)
                    return {
                        'endpoints': validated.endpoints, 'cases': validated.cases,
                        'requirement_targets': {
                            key: 'backend' if key in validated.backend_requirement_ids else 'browser'
                            for key in sorted(known)
                        },
                    }
                return data

            def as_contract(self):
                partition = self.requirement_targets.model_dump()
                return canonical_contract.model_validate({
                    'endpoints': self.endpoints, 'cases': self.cases,
                    'backend_requirement_ids': [key for key, target in partition.items() if target == 'backend'],
                    'browser_requirement_ids': [key for key, target in partition.items() if target == 'browser'],
                })

            @model_validator(mode='after')
            def coherent(self):
                self.as_contract()
                return self

        contract = create_model('KeyedRequirementsAPI', __base__=KeyedContract,
            endpoints=(list[endpoint], Field(min_length=1, max_length=4)),
            cases=(list[case], Field(min_length=2, max_length=8)),
            requirement_targets=(targets, ...))
    return create_model('CustomDesignContract', __base__=StrictModel, api_contract=(contract,...))


def staged_plan(call, context):
    from app.browser_plan import preserve_requested_check
    plan = call('Planning','planning',Plan,context,GENERAL_PLANNING+'\n'+CONTRACT+'''
Planning requirements stage only. Return a concise Plan with requirements, acceptance criteria and architecture prose.
Keep separate backend rules and browser-only requirements. Do not embed an API JSON contract or write code yet.
The next internal Planning design stage will specify routes and ordered examples from these exact requirements.
''')
    plan = Plan.model_validate({**plan.model_dump(),'design':preserve_requested_check(
        plan.design.split(MARKER)[0], context.get('idea',''))})
    design = call('Planning','custom_api_design',design_schema(plan, keyed_partition=True),
        {'plan':plan.model_dump(),'idea':context.get('idea',''),'feedback':context.get('feedback','')},
        API_PROMPT+'\nReturn only api_contract. Keep all existing requirement IDs and wording; no other Plan fields. '
        'WIRE FORMAT: replace backend_requirement_ids and browser_requirement_ids with requirement_targets. '
        'This object must contain every supplied requirement ID as a key with exactly one value: backend or browser. '
        'Do not emit the two ID lists; the controller derives them from requirement_targets. '
        'Always write each endpoint request list explicitly. For a state GET with request=[], every GET case has values={}; '
        'never copy POST input fields into a GET state case.\n'+CONTRACT)
    result = embed(APIPlan.model_validate({**plan.model_dump(),'api_contract':design.api_contract.as_contract().model_dump()}))
    return Plan.model_validate({**result.model_dump(),'clarifications':list(dict.fromkeys(result.clarifications+plan_findings(result.model_dump())))})
