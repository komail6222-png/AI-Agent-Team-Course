"""Opt-in Quality protocol: bind test inputs, independently ask for their answers, freeze the resulting suite."""
import json

from pydantic import Field, create_model

from app.custom_api import CustomAPI, approved_api, validate_test_isolation
from app.custom_web import validate_piece
from app.providers import ProviderError
from app.schemas import SourceFile, StrictModel

MARKER='Quality input protocol: bound-v1'
CHOICES_MARKER='Quality allowed choices: '
SCORE_MARKER='Quality answer key: '


def generate(call,plan):
    from app.quality_cases import _independent, compile_independent_tests, new_input_suggestions
    api=approved_api(plan)
    writes=[e for e in api.endpoints if e.method=='POST' and e.request]
    reads=[e for e in api.endpoints if e.method=='GET' and not e.request]
    if len(writes)!=1 or len(reads)>1 or len(api.endpoints)!=1+len(reads):
        raise ProviderError('Bound Quality inputs require one parameterized POST and at most one state GET; review the selected protocol')
    write=writes[0]
    read=reads[0] if reads else None
    if read and {(f.name,f.type) for f in write.response}!={(f.name,f.type) for f in read.response}:
        raise ProviderError('Bound Quality inputs require matching calculation/state response fields')
    success=next((c for c in api.cases if c.status<300 and (c.method,c.path)==(write.method,write.path)
                  and {f.name for f in write.response if f.required}<=c.expected.keys()),None)
    restore=None
    if success and read:
        for case in api.cases[api.cases.index(success)+1:]:
            if case.method=='POST' and case.status<300:
                break
            if case.status<300 and case.path==read.path and case.expected==success.expected:
                restore=case
                break
    invalid=next((c for c in api.cases if c.status>=400 and (c.method,c.path)==(write.method,write.path)),None)
    suggestion=next((c for c in new_input_suggestions(api) if (c['method'],c['path'])==(write.method,write.path)),None)
    if read and not restore:
        raise ProviderError('Bound Quality inputs require an approved save/restore/rejection scenario')
    if not all((success,invalid,suggestion)):
        raise ProviderError('Bound Quality inputs require approved success and rejection examples and new test data')
    traced=success.requirement_ids+invalid.requirement_ids+(restore.requirement_ids if restore else [])
    if set(traced)!=set(api.backend_requirement_ids):
        raise ProviderError('Bound Quality input scenario does not cover the approved backend requirement IDs')
    expected=expected_schema(write)
    design=plan['design'].split('\n\nCustom API contract (custom-api-v2):\n',1)[0]
    context={'requirements':plan['requirements'],'endpoint':write.model_dump(),
             'fixed_input':suggestion['values'],'approved_design':design}
    choices_lines=[line.removeprefix(CHOICES_MARKER) for line in design.splitlines()
                   if line.startswith(CHOICES_MARKER)]
    score_lines=[line.removeprefix(SCORE_MARKER) for line in design.splitlines()
                 if line.startswith(SCORE_MARKER)]
    if score_lines and not choices_lines:
        raise ProviderError('Quality answer key requires approved allowed choices')
    if choices_lines:
        try:
            choices=json.loads(choices_lines[0])
        except ValueError:
            raise ProviderError('Invalid approved Quality allowed choices') from None
        names={field.name for field in write.request}
        if (len(choices_lines)!=1 or read or not isinstance(choices,dict) or set(choices)!=names
                or any(field.type!='string' or not field.required for field in write.request)
                or any(not isinstance(values,list) or not 1<=len(values)<=20
                       or any(not isinstance(value,str) or not value.strip() for value in values)
                       for values in choices.values())):
            raise ProviderError('Quality allowed choices must cover all required strings on a stateless route')
        if set(context['fixed_input'])!=names or any(value not in choices[key]
                                                  for key,value in context['fixed_input'].items()):
            raise ProviderError('Suggested Quality input is outside the approved choices')
        if score_lines:
            answer=score_from_key(score_lines,choices,write,api,context['fixed_input'])
        else:
            result=call('Quality','custom_backend_expected',expected,context,
                    'Calculate the expected response for exactly fixed_input using the approved design. '
                    'Every input is a valid option. For a quiz, evaluate each answer separately and sum the correct matches; '
                    'a valid incorrect answer earns zero for that question. Return only the requested response fields.')
            answer=result.model_dump(by_alias=True,exclude_unset=True)
    else:
        answer=calculate_expected(call,expected,context)
    cases=[{**success.model_dump(),'values':suggestion['values'],'expected':answer}]
    if restore:
        cases.append({**restore.model_dump(),'expected':answer})
    cases.append({**invalid.model_dump(),'expected':{}})
    if restore:
        cases.append({**restore.model_dump(),'expected':answer})
    independent=CustomAPI.model_validate({**api.model_dump(),'cases':cases})
    _independent(api,independent)
    provenance='approved answer key computes expected values' if score_lines else 'Quality independently supplies expected values'
    content=f'# quality-bound-inputs-v1: fixed fresh inputs; {provenance}.\n'+compile_independent_tests(independent)
    validate_piece('tests/test_app.py',content)
    validate_test_isolation(content)
    return SourceFile(path='tests/test_app.py',content=content)


def expected_schema(write):
    """Strict model of the write endpoint's response fields, used for Quality's independent expected result."""
    fields={}
    for i,field in enumerate(write.response):
        kind={'string':str,'number':float,'integer':int,'boolean':bool,'array':list,'object':dict}[field.type]
        if field.nullable or not field.required:
            kind=kind|None
        options={'alias':field.name}
        if field.type in {'string','number','integer','boolean'}:
            options['strict']=True
        if field.minimum is not None:
            options['ge']=field.minimum
        if field.maximum is not None:
            options['le']=field.maximum
        fields[f'value_{i}']=(kind,Field(default=... if field.required else None,**options))
    return create_model('BoundExpectedResult',__base__=StrictModel,**fields)


def score_from_key(lines,choices,endpoint,api,inputs):
    try:
        key=json.loads(lines[0])
    except ValueError:
        raise ProviderError('Invalid approved Quality answer key') from None
    if (len(lines)!=1 or not isinstance(key,dict) or set(key)!=set(choices)
            or any(not isinstance(value,str) or value not in choices[name] for name,value in key.items())
            or [(field.name,field.type) for field in endpoint.response]!=[('score','integer')]):
        raise ProviderError('Quality answer key must map every approved choice field to one answer and return an integer score')
    for case in api.cases:
        valid=all(case.values.get(name) in options for name,options in choices.items())
        if ((case.status<300)!=valid or
                (valid and case.expected.get('score')!=sum(case.values[name]==value for name,value in key.items()))):
            raise ProviderError('Quality answer key disagrees with an approved example')
    return {'score':sum(inputs[name]==value for name,value in key.items())}


def calculate_expected(call,expected,context):
    schema=create_model('BoundQualityCalculation',__base__=StrictModel,
                        input_is_valid=(bool,...),expected=(expected|None,Field(default=None)))
    result=call('Quality','custom_backend_expected',schema,context,
        '''You are Quality independently calculating the expected result for EXACTLY fixed_input.
You are not given Development source, its output or approved expected answers. Do not substitute examples
from the requirements for the fixed input. Use approved_design to distinguish valid but incorrect answers from
invalid options. Check business-rule validity, then return input_is_valid=true
and the independently calculated expected response. Echo fields must reflect fixed_input, not old examples.
If it is not valid under the requirements, return input_is_valid=false and expected=null; do not guess.
The platform checks rejection and any approved state restoration separately. JSON only, no code.''')
    if not result.input_is_valid or result.expected is None:
        raise ProviderError('Bound independent input needs human validity review; no oracle was accepted')
    return result.expected.model_dump(by_alias=True,exclude_unset=True)
