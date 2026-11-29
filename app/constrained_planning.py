"""Opt-in Planning: requirements, route declarations, then route-bound acceptance examples."""
from typing import Literal, Union

from pydantic import Field, ValidationError, create_model, model_validator

from app.custom_api import APIEndpoint, APIField, APIPlan, ContractError, CustomAPI, MARKER, embed
from app.browser_plan import PREFIX as BROWSER_PREFIX, create_list_routes
from app.custom_web import CONTRACT, plan_findings
from app.prompts import GENERAL_PLANNING
from app.schemas import Plan, StrictModel
from app.traceability import validation_feedback


def routes_schema(plan, *, keyed_partition=False):
    known={item.id for item in plan.requirements}
    reference=Literal[tuple(sorted(known))]
    endpoint=create_model('ExplicitRoute',__base__=APIEndpoint,
        request=(list[APIField],Field(max_length=8)))
    class Routes(StrictModel):
        @model_validator(mode='after')
        def coherent(self):
            back,front=self.backend_requirement_ids,self.browser_requirement_ids
            if set(back)&set(front) or len(back+front)!=len(known) or set(back+front)!=known:
                raise ContractError('Partition every existing requirement ID exactly once between backend and browser targets')
            if len({(e.method,e.path) for e in self.endpoints})!=len(self.endpoints):
                raise ContractError('Declare each method/path pair exactly once')
            create_list_routes(plan.design, self.endpoints, front)
            return self
    canonical=create_model('RouteDeclarations',__base__=Routes,
        endpoints=(list[endpoint],Field(min_length=1,max_length=4)),
        backend_requirement_ids=(list[reference],Field(min_length=1,max_length=12)),
        browser_requirement_ids=(list[reference],Field(max_length=12)))
    if not keyed_partition:
        return canonical

    targets=create_model('RouteRequirementTargets',__base__=StrictModel,**{
        key:(Literal['backend','browser'],...) for key in sorted(known)
    })

    class KeyedRoutes(StrictModel):
        @model_validator(mode='before')
        @classmethod
        def legacy_partition(cls,data):
            if isinstance(data,dict) and 'requirement_targets' not in data:
                routes=canonical.model_validate(data)
                return {'endpoints':routes.endpoints,'requirement_targets':{
                    key:'backend' if key in routes.backend_requirement_ids else 'browser' for key in sorted(known)
                }}
            if isinstance(data,dict) and isinstance(data.get('requirement_targets'),dict):
                if set(data['requirement_targets'])!=known:
                    raise ContractError('Requirement targets must contain every existing requirement ID and no extra IDs')
            return data

        def as_routes(self):
            partition=self.requirement_targets.model_dump()
            if 'backend' not in partition.values():
                raise ContractError('At least one requirement must target the backend for an API design')
            return canonical.model_validate({'endpoints':self.endpoints,
                'backend_requirement_ids':[key for key,target in partition.items() if target=='backend'],
                'browser_requirement_ids':[key for key,target in partition.items() if target=='browser']})

        @model_validator(mode='after')
        def coherent(self):
            self.as_routes()
            return self

    return create_model('KeyedRouteDeclarations',__base__=KeyedRoutes,
        endpoints=(list[endpoint],Field(min_length=1,max_length=4)),requirement_targets=(targets,...))


def cases_schema(routes, *, empty_invalid_expected=False):
    """Successful cases cannot invent paths, methods, request or response field names."""
    reference=Literal[tuple(routes.backend_requirement_ids)]
    alternatives=[]
    for index,endpoint in enumerate(routes.endpoints):
        request_fields={}
        for i,field in enumerate(endpoint.request):
            description=f'Form string representing a {field.type}.'
            if field.minimum is not None:
                description+=f' Minimum inclusive: {field.minimum:g}.'
            if field.maximum is not None:
                description+=f' Maximum inclusive: {field.maximum:g}.'
            request_fields[f'value_{i}']=(str,Field(default=... if field.required else None,
                alias=field.name,description=description))
        values=create_model(f'Route{index}Values',__base__=StrictModel,**request_fields)
        response_fields={}
        for field_index,field in enumerate(endpoint.response):
            kind={'string':str,'number':float,'integer':int,'boolean':bool,'object':dict,'array':list}[field.type]
            if field.nullable or not field.required:
                kind=kind|None
            options={'strict':True} if field.type in {'string','number','integer','boolean'} else {}
            if field.minimum is not None:
                options['ge']=field.minimum
            if field.maximum is not None:
                options['le']=field.maximum
            response_fields[f'value_{field_index}']=(kind,Field(default=... if field.required else None,alias=field.name,**options))
        expected=create_model(f'Route{index}Expected',__base__=StrictModel,**response_fields)
        common={'method':(Literal[endpoint.method],...), 'path':(Literal[endpoint.path],...),
            'requirement_ids':(list[reference],Field(min_length=1,max_length=8))}
        alternatives.append(create_model(f'Route{index}Success',__base__=StrictModel,**common,
            status=(Literal[200,201],...),values=(values,...),expected=(expected,...)))
        # Invalid cases deliberately allow bad form keys/values to test rejection; route and trace IDs stay known.
        invalid_expected=StrictModel if empty_invalid_expected else dict
        alternatives.append(create_model(f'Route{index}Invalid',__base__=StrictModel,**common,
            status=(Literal[400,404,409,422],...),values=(dict[str,str],Field(max_length=8)),
            expected=(invalid_expected,Field(default_factory=invalid_expected))))
    candidate=Union[tuple(alternatives)]
    class Cases(StrictModel):
        @model_validator(mode='after')
        def complete(self):
            try:
                api=CustomAPI.model_validate({**routes.model_dump(),
                    'cases':[case.model_dump(by_alias=True,exclude_unset=True) for case in self.cases]})
            except ValidationError as error:
                findings=validation_feedback(error)
                raise ContractError(findings[0] if findings else
                    'Examples must cover backend IDs, successful routes, approved bounds/types and an invalid request') from None
            reads={}
            for case in api.cases:
                if case.status>=300:
                    continue
                if case.method=='POST':
                    reads.clear()
                elif not case.values:
                    expected=reads.setdefault(case.path,{})
                    if any(key in expected and expected[key]!=value for key,value in case.expected.items()):
                        raise ContractError('Identical empty GET examples cannot expect different values without a successful POST between them; declare calculation inputs in the route request and supply them in each example')
                    expected.update(case.expected)
            return self
    return create_model('RouteBoundExamples',__base__=Cases,cases=(list[candidate],Field(min_length=2,max_length=8)))


def constrained_plan(call,context):
    from app.browser_plan import preserve_requested_check
    plan=call('Planning','planning',Plan,context,GENERAL_PLANNING+'\n'+CONTRACT+
        '\nDraft requirements and architecture prose only; separate backend behavior from browser-only requirements. Do not embed API JSON.')
    plan=Plan.model_validate({**plan.model_dump(),'design':preserve_requested_check(
        plan.design.split(MARKER)[0], context.get('idea',''))})
    browser_guidance = (' A Browser acceptance v1 create_list plan requires two routes: the declared POST '
                        'to save the item and a GET with request=[] and a single array response field. '
                        'Declare both methods even when they share the same path.' if BROWSER_PREFIX in plan.design else '')
    routes=call('Planning','custom_api_routes',routes_schema(plan,keyed_partition=True),{'plan':plan.model_dump(),'idea':context.get('idea',''),'feedback':context.get('feedback','')},
        CONTRACT+'\nReturn endpoints and requirement_targets only. In requirement_targets give every existing requirement ID '
        'one value, backend or browser. Include at least one backend target. The controller derives both ID lists; '
        'do not emit them. No cases or source code. Declare every user input that changes a route result in its request list. '
        'Use a POST with typed request fields for form calculations, even if they do not save data. '
        'Declare only routes needed by the requirements. A stateless calculator needs only its calculation POST. '
        'Do not add a GET for showing the form, clearing fields, or returning data that the app does not save. '
        'Use request=[] only for routes that actually need no input.'+browser_guidance).as_routes()
    examples=call('Planning','custom_api_cases',cases_schema(routes,empty_invalid_expected=True),{'plan':plan.model_dump(),'routes':routes.model_dump(),'feedback':context.get('feedback','')},
        'Return 2-8 ordered acceptance examples for these exact routes. Plan at least one 200 or 201 case for each '
        'declared method/path before adding more examples. GET and POST on the same path need separate successful cases. '
        'Across the cases, cite every backend_requirement_id at least once and omit browser IDs. '
        'For successful cases use form strings within the declared request bounds and typed expected values for every required response field. '
        'Use plain numeric strings for numeric inputs, without units, percent signs or grouping separators. '
        'Put missing, malformed or out-of-range inputs only in 4xx cases, never in 200 or 201 cases. '
        'Before returning, compare each successful input with that route’s inclusive minimum and maximum. '
        'If validation_feedback is present, correct the examples it identifies while preserving the route declarations. '
        'Include a 4xx case with genuinely invalid input and expected={}. The runtime owns input-rejection messages. '
        'Empty GET requests have values={}. '
        'State persists across cases. Calculate expected values independently. Never change routes or requirement IDs.')
    api=CustomAPI.model_validate({**routes.model_dump(),'cases':[case.model_dump(by_alias=True,exclude_unset=True) for case in examples.cases]})
    result=embed(APIPlan.model_validate({**plan.model_dump(),'api_contract':api.model_dump()}))
    return Plan.model_validate({**result.model_dump(),'clarifications':list(dict.fromkeys(result.clarifications+plan_findings(result.model_dump())))})
