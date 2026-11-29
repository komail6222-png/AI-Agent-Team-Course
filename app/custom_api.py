"""Versioned API contracts and trusted Docker test source; never execute generated Python here."""
import ast
import json
import math
import re
from typing import Literal

from pydantic import Field, ValidationError, model_validator

from app.schemas import FixedFeedback, Plan, Requirement, StrictModel

MARKER = '\n\nCustom API contract (custom-api-v2):\n'


class ContractError(FixedFeedback):
    """Fixed API-contract findings; safe as bounded Planning retry feedback."""


def repair_generated_api(schema, value):
    """Normalize unambiguous formatting defects in fresh model output only."""
    try:
        data = json.loads(value) if isinstance(value, str) else value
    except ValueError:
        return value
    contract = data.get('api_contract') if isinstance(data, dict) and issubclass(schema, APIPlan) else data
    if not isinstance(contract, dict) or not isinstance(contract.get('endpoints'), list):
        return value

    endpoints = []
    for endpoint in contract['endpoints']:
        if endpoint not in endpoints:
            endpoints.append(endpoint)
    repaired = []
    for endpoint in endpoints:
        if not isinstance(endpoint, dict):
            repaired.append(endpoint)
            continue
        endpoint = dict(endpoint)
        for key in ('request', 'response'):
            if isinstance(endpoint.get(key), list):
                endpoint[key] = [
                    {name: entry for name, entry in field.items() if name not in ('minimum', 'maximum')}
                    if isinstance(field, dict) and field.get('type') in ('string', 'boolean', 'object', 'array')
                    and all(field.get(bound) is None or type(field[bound]) in (int, float) and field[bound] == 0
                            for bound in ('minimum', 'maximum'))
                    else field for field in endpoint[key]
                ]
        repaired.append(endpoint)
    # Compare validated endpoint definitions so omitted defaults do not make a duplicate look distinct.
    distinct = []
    definitions = set()
    for endpoint in repaired:
        try:
            definition = APIEndpoint.model_validate(endpoint).model_dump_json()
        except ValidationError:
            distinct.append(endpoint)
            continue
        if definition not in definitions:
            definitions.add(definition)
            distinct.append(endpoint)
    repaired = distinct
    cases = contract.get('cases')
    if isinstance(cases, list):
        read_paths = {
            endpoint['path'] for endpoint in repaired
            if isinstance(endpoint, dict) and endpoint.get('method') == 'GET'
            and isinstance(endpoint.get('path'), str) and endpoint.get('request', []) == []
        }
        cases = [
            {**case, 'values': {}} if isinstance(case, dict)
            and case.get('method') == 'GET' and isinstance(case.get('path'), str)
            and case['path'] in read_paths and case.get('status') in (200, 201)
            and isinstance(case.get('values'), dict) and isinstance(case.get('expected'), dict)
            and all(key in case['expected'] and type(case['expected'][key]) in (str, int, float)
                    and entry == str(case['expected'][key]) for key, entry in case['values'].items())
            else case for case in cases
        ]
    if repaired == contract['endpoints'] and cases == contract.get('cases'):
        return value
    contract = {**contract, 'endpoints': repaired}
    if 'cases' in contract:
        contract['cases'] = cases
    return {**data, 'api_contract': contract} if issubclass(schema, APIPlan) else contract


def matches(field,value,form=False):
    if value is None:
        return field.nullable and not form
    kind=field.type
    if form:
        if kind=='string':
            return not field.required or bool(value.strip())
        if kind=='integer':
            if not re.fullmatch(r'[+-]?[0-9]+',value):
                return False
            value=int(value)
        elif kind=='number':
            try:
                value=float(value)
            except ValueError:
                return False
        elif kind=='boolean':
            return value in {'true','false'}
    else:
        valid=(isinstance(value,str) if kind=='string' else type(value) is int if kind=='integer' else type(value) in (int,float) if kind=='number' else type(value) is bool if kind=='boolean' else isinstance(value,dict) if kind=='object' else isinstance(value,list))
        if not valid:
            return False
    return kind not in {'number','integer'} or (math.isfinite(value) and (field.minimum is None or value>=field.minimum) and (field.maximum is None or value<=field.maximum))


class APIField(StrictModel):
    name: str = Field(pattern=r'^[a-z][a-z0-9_]{0,31}$')
    type: Literal['string', 'number', 'integer', 'boolean', 'object', 'array']
    required: bool = True
    nullable: bool = False
    minimum: float | None = None
    maximum: float | None = None

    @model_validator(mode='after')
    def bounds(self):
        if any(v is not None and not math.isfinite(v) for v in (self.minimum,self.maximum)):
            raise ContractError('Finite bounds required')
        if self.minimum is not None and self.maximum is not None and self.minimum>self.maximum:
            raise ContractError('Reversed bounds')
        if self.type not in {'number','integer'} and (self.minimum is not None or self.maximum is not None):
            raise ContractError('Bounds apply to numeric fields. Omit minimum and maximum on string, boolean, object and array fields; keep real numeric limits on number or integer fields.')
        return self


class APIEndpoint(StrictModel):
    method: Literal['GET','POST']
    path: str = Field(pattern=r'^/api/[a-z][a-z0-9_-]{0,31}$')
    request: list[APIField] = Field(default_factory=list,max_length=8)
    response: list[APIField] = Field(min_length=1,max_length=10)

    @model_validator(mode='after')
    def fields(self):
        for fields in (self.request,self.response):
            if len({f.name for f in fields})!=len(fields):
                raise ContractError('Duplicate API fields')
        if any(f.type in {'object','array'} or f.nullable for f in self.request):
            raise ContractError('Form requests use non-null scalar string values')
        return self


class APICase(StrictModel):
    method: Literal['GET','POST']
    path: str
    values: dict[str,str] = Field(default_factory=dict,max_length=8)
    status: Literal[200,201,400,404,409,422]
    expected: dict = Field(default_factory=dict)
    requirement_ids: list[str] = Field(min_length=1,max_length=8)


class CustomAPI(StrictModel):
    version: Literal['custom-api-v2'] = 'custom-api-v2'
    endpoints: list[APIEndpoint] = Field(min_length=1,max_length=4)
    backend_requirement_ids: list[str] = Field(min_length=1,max_length=12)
    browser_requirement_ids: list[str] = Field(default_factory=list,max_length=12)
    cases: list[APICase] = Field(min_length=2,max_length=8,description='Ordered acceptance sequence; state persists between cases. Include independent success values and invalid-input preservation.')

    @model_validator(mode='after')
    def coherent(self):
        routes={(e.method,e.path) for e in self.endpoints}
        if len(routes)!=len(self.endpoints):
            raise ContractError('Duplicate API route: declare each method/path pair once in endpoints; put repeated calls only in cases')
        back,front=set(self.backend_requirement_ids),set(self.browser_requirement_ids)
        if back & front or len(back)!=len(self.backend_requirement_ids) or len(front)!=len(self.browser_requirement_ids):
            raise ContractError('Separate unique backend and browser requirement targets: put each ID in exactly one list; never repeat an ID or put it in both lists')
        if any(not re.fullmatch(r'REQ-\d{2,3}',v) for v in back|front):
            raise ContractError('Invalid requirement ID')
        traced=set()
        successes=set()
        for case in self.cases:
            if (case.method,case.path) not in routes:
                raise ContractError('Case route must match a declared endpoint exactly: copy both method and path from endpoints into cases')
            if not set(case.requirement_ids)<=back:
                raise ContractError('Case requirement_ids must come only from backend_requirement_ids; keep browser requirements in browser_requirement_ids')
            if len(set(case.requirement_ids))!=len(case.requirement_ids):
                raise ContractError('Duplicate case requirement target')
            traced.update(case.requirement_ids)
            if case.status<300:
                successes.add((case.method,case.path))
                endpoint=next(e for e in self.endpoints if (e.method,e.path)==(case.method,case.path))
                if set(case.values)-{f.name for f in endpoint.request}:
                    raise ContractError('Successful case uses unknown request fields: values must use only names in that exact endpoint request; a GET state endpoint with request=[] needs values={}')
                if {f.name for f in endpoint.response if f.required}-set(case.expected):
                    raise ContractError('Successful case must supply required expected response fields')
                if {f.name for f in endpoint.request if f.required}-set(case.values):
                    raise ContractError('Successful case is missing a required request field')
                if any(not matches(f,case.values[f.name],True) for f in endpoint.request if f.name in case.values):
                    raise ContractError('Successful case contradicts approved request types or bounds')
                if set(case.expected)-{f.name for f in endpoint.response} or any(not matches(f,case.expected[f.name]) for f in endpoint.response if f.name in case.expected):
                    raise ContractError('Successful expected values contradict approved response types or bounds')
        if traced!=back:
            raise ContractError('Cases must trace every backend requirement ID at least once')
        if successes!=routes:
            raise ContractError('Each API route needs at least one successful case')
        if not any(c.status>=400 for c in self.cases):
            raise ContractError('Include at least one invalid request case with a 4xx status')
        encoded=json.dumps(self.model_dump(),allow_nan=False)
        if len(encoded)>6000:
            raise ContractError('Keep the approved API contract compact')
        return self


class APIPlan(Plan):
    api_contract: CustomAPI

    @model_validator(mode='after')
    def maps_requirements(self):
        # Checked inside the schema so a mismatch is retried with fixed feedback instead of failing the plan.
        api=self.api_contract
        if set(api.backend_requirement_ids+api.browser_requirement_ids)!={r.id for r in self.requirements}:
            raise ContractError('Split every requirement ID exactly once between backend_requirement_ids and browser_requirement_ids')
        from app.browser_plan import create_list_check
        create_list_check(self.design.split(MARKER)[0], api)
        return self


class ReviseCustomContract(StrictModel):
    version: int = Field(ge=1)
    digest: str = Field(pattern=r'^[a-f0-9]{64}$')
    api_contract: CustomAPI
    requirements: list[Requirement] | None = Field(default=None, min_length=1, max_length=20)
    assumptions: list[str] | None = Field(default=None, max_length=20)
    design_narrative: str | None = Field(default=None, min_length=20, max_length=8000)
    summary: str | None = Field(default=None, min_length=10, max_length=4000)


def conflicting_error_examples(api):
    response_fields={(route.method,route.path):{field.name for field in route.response}
                     for route in api.endpoints}
    return [number for number,case in enumerate(api.cases,1)
            if case.status>=400 and response_fields[(case.method,case.path)] & case.expected.keys()]


def clarify_contract(current, request):
    """Validate exact human edits; preserve IDs, pending questions and old artifacts without inference."""
    from app.custom_web import plan_findings
    requirements = request.requirements or [Requirement.model_validate(item) for item in current['requirements']]
    if {item.id for item in requirements} != {item['id'] for item in current['requirements']}:
        raise ValueError('Keep the existing requirement IDs; ask Planning to add or remove requirements')
    narrative = request.design_narrative if request.design_narrative is not None else current['design'].split(MARKER)[0]
    if MARKER in narrative:
        raise ValueError('Architecture explanation cannot contain another API contract')
    proposed = APIPlan.model_validate({**current, 'design':narrative,
        'summary':request.summary if request.summary is not None else current['summary'],
        'assumptions':request.assumptions if request.assumptions is not None else current['assumptions'],
        'requirements':[item.model_dump() for item in requirements], 'api_contract':request.api_contract.model_dump()})
    plan = embed(proposed)
    old_findings = plan_findings(current)
    questions = [question for question in current.get('clarifications', []) if question not in old_findings]
    return Plan.model_validate({**plan.model_dump(), 'clarifications':list(dict.fromkeys(questions + plan_findings(plan.model_dump())))})


def embed(plan):
    data=plan.model_dump()
    api=CustomAPI.model_validate(data.pop('api_contract'))
    if set(api.backend_requirement_ids+api.browser_requirement_ids)!={r['id'] for r in data['requirements']}:
        raise ValueError('API targets must map every requirement exactly once')
    data['design']=data['design'].split(MARKER)[0]+MARKER+json.dumps(api.model_dump(),ensure_ascii=False,separators=(',',':'))
    return Plan.model_validate(data)


def approved_api(plan):
    parts=plan['design'].split(MARKER)
    if len(parts)!=2:
        raise ValueError('Missing approved custom API contract')
    api=CustomAPI.model_validate_json(parts[1])
    if set(api.backend_requirement_ids+api.browser_requirement_ids)!={r['id'] for r in plan['requirements']}:
        raise ValueError('API targets no longer match approved requirements')
    return api


def validate_domain_contract(content,api):
    names={f.name for e in api.endpoints for f in e.request}
    strings,keywords=set(),set()
    for node in ast.walk(ast.parse(content)):
        if isinstance(node,ast.Constant) and isinstance(node.value,str):
            strings.add(node.value)
        if isinstance(node,ast.keyword) and node.arg:
            keywords.add(node.arg)  # dict(total=...) names a response key without a string literal
        if isinstance(node,ast.Subscript) and isinstance(node.value,ast.Name) and node.value.id=='values' and isinstance(node.slice,ast.Constant):
            if node.slice.value not in names:
                raise ValueError('Domain reads an undeclared API request key; use only approved field names')
        if isinstance(node,ast.Call) and isinstance(node.func,ast.Attribute) and isinstance(node.func.value,ast.Name) and node.func.value.id=='values' and node.func.attr=='get' and node.args and isinstance(node.args[0],ast.Constant):
            if node.args[0].value not in names:
                raise ValueError('Domain reads an undeclared API request key; use only approved field names')
    # Presence checks only, so they stay lenient: a route may be matched as '/api/x', 'api/x' or 'x', and a response
    # key may appear anywhere as a literal or keyword. A complete absence is a cheap, certain contract mismatch.
    for endpoint in api.endpoints:
        suffix=endpoint.path.removeprefix('/api/')
        if not strings & {endpoint.path,'api/'+suffix,suffix}:
            raise ValueError('Domain does not handle every approved route; compare path exactly with each api_contract path')
        if any(f.required and f.name not in strings|keywords for f in endpoint.response):
            raise ValueError('Domain never returns an approved response field; use the exact api_contract response names as dict keys')


def validate_bindings(contents,api):
    from html.parser import HTMLParser
    class IDs(HTMLParser):
        def __init__(self):
            super().__init__()
            self.ids=[]
        def handle_starttag(self,tag,attrs):
            if dict(attrs).get('id'):
                self.ids.append(dict(attrs)['id'])
    html=IDs()
    html.feed(contents['static/index.html'])
    if len(set(html.ids))!=len(html.ids):
        raise ValueError('HTML IDs must be unique')
    js=contents['static/app.js']
    ids=set(html.ids)|set(re.findall(r'\.id\s*=\s*[\'\"]([a-zA-Z0-9_-]+)[\'\"]',js))
    refs=set(re.findall(r'getElementById\(\s*[\'\"]([a-zA-Z0-9_-]+)[\'\"]',js))
    refs.update(re.findall(r'querySelector\(\s*[\'\"]#([a-zA-Z0-9_-]+)[\'\"]\s*\)',js))
    if not refs<=ids:
        raise ValueError('JavaScript references an undeclared DOM ID')
    routes={e.path.removeprefix('/') for e in api.endpoints}
    # GET routes with approved request fields need a query string. Accept exactly two literal forms whose suffix is
    # a URLSearchParams variable: fetch('api/x?' + params) and fetch(`api/x?${params}`). Anything else stays rejected.
    parameters=re.findall(r'\b(?:const|let|var)\s+([a-zA-Z_$][\w$]*)\s*=\s*new\s+URLSearchParams\b',js)
    query_routes={e.path.removeprefix('/') for e in api.endpoints if e.method=='GET' and e.request}
    fetches=[]
    for quoted,quoted_query,variable,template,template_query,template_variable in re.findall(
            r'\bfetch\s*\(\s*(?:[\'"](api/[a-z][a-z0-9_-]{0,31})(\?)?[\'"](?:\s*\+\s*([a-zA-Z_$][\w$]*)(?:\.toString\(\))?)?'
            r'|`(api/[a-z][a-z0-9_-]{0,31})(?:(\?)\$\{\s*([a-zA-Z_$][\w$]*)(?:\.toString\(\))?\s*\})?`)\s*[,)]',js):
        route,query,suffix=(quoted,quoted_query,variable) if quoted else (template,template_query,template_variable)
        if bool(query)!=bool(suffix) or query and (route not in query_routes or suffix not in parameters):
            raise ValueError('Use literal relative fetch URLs from the approved API contract')
        fetches.append(route)
    if len(fetches)!=len(re.findall(r'\bfetch\s*\(',js)) or set(fetches)!=routes:
        raise ValueError('Use literal relative fetch URLs from the approved API contract')
    fields={f.name for e in api.endpoints for f in e.request}
    appended={key for variable in parameters for key in re.findall(r'(?<![\w$])'+re.escape(variable)+r'\.(?:append|set)\(\s*[\'\"]([^\'\"]{1,64})[\'\"]\s*,',js)}
    # Object-literal initialisers such as new URLSearchParams({amount: value}) must also use approved names.
    for literal in re.findall(r'\bnew\s+URLSearchParams\s*\(\s*\{([^{}]*)\}',js):
        appended.update(re.findall(r'(?:^|,)\s*[\'"]?([a-zA-Z_$][\w$]*)[\'"]?\s*(?=[:,]|$)',literal.strip()))
    if not appended<=fields:
        raise ValueError('Form fields must match the approved API request names')


URL_HELPERS = {'urlencode','quote','quote_plus'}  # Pure string encoders, as used by the supplied Quality test helper.


def validate_test_isolation(content):
    for node in ast.walk(ast.parse(content)):
        if isinstance(node,ast.Import) and any(a.name not in {'io','json','pytest'} or a.asname for a in node.names):
            raise ValueError('Independent tests may import only io, json, pytest, urllib.parse encoders and the real application')
        if isinstance(node,ast.ImportFrom) and node.module=='urllib.parse':
            if any(a.name not in URL_HELPERS or a.asname for a in node.names):
                raise ValueError('Independent tests may import only urlencode/quote helpers from urllib.parse')
            continue
        if isinstance(node,ast.ImportFrom) and (node.module!='app' or any(a.name!='application' or a.asname for a in node.names)):
            raise ValueError('Import the real application directly; do not import domain/controller modules')
        if isinstance(node,(ast.Assign,ast.AnnAssign,ast.AugAssign)):
            targets=node.targets if isinstance(node,ast.Assign) else [node.target]
            if any(isinstance(t,ast.Attribute) or isinstance(t,ast.Name) and t.id in {'application','handle'} for target in targets for t in ast.walk(target)):
                raise ValueError('Independent tests must not overwrite imported behavior or module attributes')


def canonical(value):
    """Recursively key-sorted copy of free-form JSON, so equal contracts always render identical bytes."""
    if isinstance(value,dict):
        return {key:canonical(value[key]) for key in sorted(value)}
    if isinstance(value,list):
        return [canonical(item) for item in value]
    return value


def contract_tests(api, *, diagnostics=False):
    # Project-authored assertions are immutable. AI tests cannot redefine these approved examples.
    # API_CONTRACT.json is stored with sorted keys and validation regenerates this file from it, while the build
    # renders it from the approved design. Case values/expected are free-form dicts whose key order the model
    # chose, so canonicalise them; otherwise a correct build fails its final byte comparison. Already-sorted
    # contracts (the only ones that could pass before) render exactly the same bytes as before.
    cases=[{**case.model_dump(),'values':canonical(case.values),'expected':canonical(case.expected)} for case in api.cases]
    source = '''import io
import json
from urllib.parse import urlencode
from app import application

CASES = json.loads('''+repr(json.dumps(cases,ensure_ascii=False))+''')
ENDPOINTS = json.loads('''+repr(json.dumps([e.model_dump() for e in api.endpoints]))+''')

def test_approved_API_sequence(tmp_path,monkeypatch):
    monkeypatch.chdir(tmp_path)
    for case in CASES:
        raw=urlencode(case['values']).encode()
        env={'REQUEST_METHOD':case['method'],'PATH_INFO':case['path'],'QUERY_STRING':raw.decode() if case['method']=='GET' else '',
             'CONTENT_LENGTH':str(len(raw)) if case['method']=='POST' else '0','wsgi.input':io.BytesIO(raw)}
        status=[]
        body=b''.join(application(env,lambda value,headers:status.append(int(value.split()[0]))))
        assert status==[case['status']], 'Approved API status expectation failed'
        payload=json.loads(body)
        assert isinstance(payload,dict), 'Return a JSON object, not a serialized JSON string'
        for key,value in case['expected'].items():
            assert key in payload and payload[key]==value, 'Approved independent expected result failed'
        if case['status']<300:
            endpoint=next(e for e in ENDPOINTS if (e['method'],e['path'])==(case['method'],case['path']))
            for field in endpoint['response']:
                if field['required']: assert field['name'] in payload, 'Missing approved response field'
                if field['name'] not in payload: continue
                value=payload[field['name']]
                if value is None and field['nullable']: continue
                kind=field['type']
                assert (isinstance(value,str) if kind=='string' else type(value) is int if kind=='integer' else type(value) in (int,float) if kind=='number' else type(value) is bool if kind=='boolean' else isinstance(value,dict) if kind=='object' else isinstance(value,list)), 'Wrong approved response type'
                if field['minimum'] is not None: assert value>=field['minimum']
                if field['maximum'] is not None: assert value<=field['maximum']
'''
    if diagnostics:
        source = source.replace('    for case in CASES:', '    for index,case in enumerate(CASES):')
        source = source.replace("'Approved API status expectation failed'",
            "'Approved API mismatch: '+json.dumps({'case':index,'kind':'status','actual':status[0] if status else None})")
        source = source.replace("'Approved independent expected result failed'",
            "'Approved API mismatch: '+json.dumps({'case':index,'kind':'expected','field':key,'actual':payload.get(key)},ensure_ascii=False)")
    return source


API_PROMPT = '''Also return api_contract (custom-api-v2) for the exact idea, not a store/CRUD substitute.
Split requirement IDs between backend behavior and planned browser experience, each exactly once.
Select 1-4 concrete GET/POST /api/name routes, exact URL-encoded request names/types/bounds,
and success JSON-object fields/types. Domain returns Python dictionaries, never json.dumps strings.
Declare each (method,path) pair exactly once in endpoints. Repeated calls belong only in cases.
Omit minimum and maximum unless a number or integer field needs a real numeric limit.
Do not use zero as a placeholder. Keep any text-length rule explicit in the requirement and its acceptance cases.
Validation and persistence do not need extra endpoints when the existing calculate/state routes implement them.
Provide 2-8 ORDERED independent acceptance cases with known expected values. State persists between cases.
Cover each backend ID and every successful route, plus invalid input and preserved state.
Keep the contract compact under 6000 JSON characters. Cases must test actual user rules, not assert success trivially.
Architecture narrative is separate from this typed contract; do not embed JSON in design yourself.
Browser targets are PLANNED until actual browser testing; backend tests cannot prove accessibility or layout.
Partition requirements exactly once: a calculation/validation/persistence requirement belongs to backend_requirement_ids;
a separate layout/keyboard requirement belongs to browser_requirement_ids. Never list the same ID in both lists.
If one requirement mixes backend and browser behavior, separate the requirements before assigning their IDs.
Example of a valid partition for four requirements: backend_requirement_ids=["REQ-01","REQ-02","REQ-03"],
browser_requirement_ids=["REQ-04"]. Adapt the requirement text to the actual user's idea, never copy a demo domain.
For a GET route with request fields, case values travel as the query string; POST values are the form body.
If validation_feedback is present, a previous answer failed those fixed checks: correct exactly those points.
'''
