"""Opt-in typed presentation data compiled through the reviewed browser runtime.

This module never invents backend logic, executes source, or accepts browser source on behalf of a human.
"""
from hashlib import sha256
from html.parser import HTMLParser
import json

from pydantic import Field, ValidationError, create_model

from app.custom_api import MARKER as API_MARKER, approved_api
from app.custom_web import validate_piece
from app.frontend_bindings import binding_contract
from app.frontend_runtime import compile_js, support, validate_markup
from app.providers import ProviderError
from app.schemas import SourceFile, StrictModel

MARKER = 'Frontend interaction protocol: views-v1'
VERSION = 'frontend-views-v1'
SCALARS = {'string', 'number', 'integer', 'boolean'}


class FieldCopy(StrictModel):
    label: str = Field(min_length=1, max_length=48, pattern=r'\S')
    unit: str = Field(default='', max_length=16)
    empty_text: str = Field(min_length=1, max_length=40, pattern=r'\S')


class BooleanCopy(StrictModel):
    label: str = Field(min_length=1, max_length=48, pattern=r'\S')
    true_text: str = Field(min_length=1, max_length=40, pattern=r'\S')
    false_text: str = Field(min_length=1, max_length=40, pattern=r'\S')
    empty_text: str = Field(min_length=1, max_length=40, pattern=r'\S')


class Messages(StrictModel):
    pending: str = Field(min_length=1, max_length=100, pattern=r'\S')
    success: str = Field(min_length=1, max_length=100, pattern=r'\S')
    error: str = Field(min_length=1, max_length=100, pattern=r'\S')


def selected(plan):
    """Only an explicit marker line in the approved narrative selects the new generation path."""
    return MARKER in {line.strip() for line in plan['design'].split(API_MARKER)[0].splitlines()}


def _layout(api, markup):
    validate_markup(markup, api)
    bindings = binding_contract(markup, api)
    actions = bindings['actions']
    if not actions or any(endpoint.method == 'GET' and endpoint.request for endpoint in api.endpoints):
        raise ProviderError('Typed frontend views require POST actions and only parameterless GET state routes')
    if any(field.type not in SCALARS for endpoint in api.endpoints for field in endpoint.response):
        raise ProviderError('Typed frontend views support scalar response fields only; review arrays or objects in another protocol')
    posts = {endpoint.path:endpoint for endpoint in api.endpoints if endpoint.method == 'POST'}
    reads = {}
    for index, endpoint in enumerate(api.endpoints):
        if endpoint.method != 'GET':
            continue
        shape = {(field.name,field.type) for field in endpoint.response}
        matches = [action for action in actions
                   if {(field.name,field.type) for field in posts[action['path']].response} == shape]
        if len(matches) != 1 or matches[0]['function'] in reads:
            raise ProviderError('Typed frontend views require one unambiguous matching state GET per action')
        reads[matches[0]['function']] = {'function':f'requestRoute{index}', 'path':endpoint.path,
                                       'fields':endpoint.response}
    return actions, posts, reads


def schema_for(api, markup):
    actions, posts, _ = _layout(api, markup)
    views = {}
    for index, action in enumerate(actions):
        fields = {f'field_{i}':(BooleanCopy if field.type == 'boolean' else FieldCopy,
                              Field(alias=field.name))
                  for i, field in enumerate(posts[action['path']].response)}
        field_schema = create_model(f'ViewFields{index}', __base__=StrictModel, **fields)
        view_schema = create_model(f'ActionView{index}', __base__=StrictModel,
                                   heading=(str,Field(min_length=1,max_length=64,pattern=r'\S')),
                                   empty_text=(str,Field(min_length=1,max_length=100,pattern=r'\S')),
                                   messages=(Messages,...), fields=(field_schema,...))
        views[f'view_{index}'] = (view_schema,...)
    return create_model('FrontendViews', __base__=StrictModel, **views)


def generation_context(api, markup):
    actions, posts, reads = _layout(api, markup)
    class Language(HTMLParser):
        lang = ''
        direction = ''
        def handle_starttag(self, tag, attrs):
            if tag == 'html':
                attrs = dict(attrs)
                self.lang, self.direction = attrs.get('lang') or '', attrs.get('dir') or ''
    language = Language()
    language.feed(markup)
    return {'protocol':VERSION, 'page_language':language.lang, 'page_direction':language.direction,
            'views':{f'view_{index}':{'method':'POST','path':action['path'],
                                    'response_fields':[field.model_dump() for field in posts[action['path']].response],
                                    'state_path':reads.get(action['function'],{}).get('path'),
                                    'status_id':action['status'],'result_id':action['result']}
                     for index, action in enumerate(actions)},
            'implementation':'The platform compiles transport, DOM rendering, submit/reset and state restoration. '
                             'Supply domain copy only; no formulas, source code, routes or DOM IDs.'}


RENDERER = '''function renderTypedView(data,result,view) {
  if (!data || typeof data !== 'object' || Array.isArray(data)) throw new Error(view.messages.error);
  const fragment=document.createDocumentFragment();
  const title=document.createElement('strong'); title.textContent=view.heading;
  fragment.append(title,document.createElement('br'));
  for (const [key,field] of Object.entries(view.fields)) {
    const value=data[key];
    if (!Object.keys(data).includes(key) && field.required) throw new Error(view.messages.error);
    let text;
    if (value == null) {
      if (field.required && !field.nullable) throw new Error(view.messages.error);
      text=field.empty_text;
    } else {
      const valid=field.type==='string' ? typeof value==='string' : field.type==='boolean' ? typeof value==='boolean' :
        typeof value==='number' && Number.isFinite(value) && (field.type!=='integer' || Number.isSafeInteger(value));
      if (!valid) throw new Error(view.messages.error);
      text=field.type==='boolean' ? (value ? field.true_text : field.false_text) : String(value)+(field.unit ? ' '+field.unit : '');
    }
    const row=document.createElement('span'); row.className='app-view-field';
    const label=document.createElement('strong'); label.textContent=field.label+': ';
    const content=document.createElement('span'); content.textContent=text;
    row.append(label,content); fragment.append(row,document.createElement('br'));
  }
  result.replaceChildren(fragment);
}

function bindTypedValidation(form,status,message) {
  form.addEventListener('invalid',event => {
    event.preventDefault();
    status.setAttribute('role','alert');
    status.textContent=message;
    if (form.querySelector(':invalid')===event.target) event.target.focus();
  },true);
}
'''


def _json(value):
    return json.dumps(value,ensure_ascii=False,separators=(',',':')).replace('\u2028','\\u2028').replace('\u2029','\\u2029')


def compile_view(spec, api, markup):
    """Compile new typed data only. No transformation of previously accepted/replayed JavaScript."""
    actions, posts, reads = _layout(api, markup)
    try:
        raw = spec.model_dump(by_alias=True) if hasattr(spec,'model_dump') else spec
        data = schema_for(api,markup).model_validate(raw).model_dump(by_alias=True)
    except (ValidationError,TypeError,ValueError):
        raise ProviderError('Typed frontend view data must match every approved scalar response field exactly') from None
    enriched = json.loads(json.dumps(data))
    lines = ['// Typed presentation protocol: views-v1. Development supplied labels; project code supplies interaction.']
    for index, action in enumerate(actions):
        view = enriched[f'view_{index}']
        restore = reads.get(action['function'])
        for field in posts[action['path']].response:
            nullable = field.nullable or bool(restore and next(f for f in restore['fields'] if f.name == field.name).nullable)
            view['fields'][field.name].update(type=field.type,required=field.required,nullable=nullable)
        lines.append(f'const viewSpec{index}='+_json(view)+';')
        lines.append(f'function renderView{index}(data,result) {{ renderTypedView(data,result,viewSpec{index}); }}')
    lines.append(RENDERER)
    lines.append('function mountTypedViews() {')
    for index, action in enumerate(actions):
        form = f'document.getElementById({_json(action["form"])})'
        result = f'document.getElementById({_json(action["result"])})'
        status = f'document.getElementById({_json(action["status"])})'
        lines.append(f'  {result}.textContent=viewSpec{index}.empty_text;')
        lines.append(f'  bindTypedValidation({form},{status},viewSpec{index}.messages.error);')
        lines.append(f'  {action["function"]}(renderView{index},viewSpec{index}.messages);')
        if action['function'] in reads:
            lines.append(f'  restoreAgentState({reads[action["function"]]["function"]},renderView{index},{status},{result});')
    lines.append("}\nif (document.readyState==='loading') document.addEventListener('DOMContentLoaded',mountTypedViews,{once:true}); else mountTypedViews();\n")
    draft = '\n'.join(lines)
    source, runtime = compile_js(draft,api,markup)
    validate_piece('static/app.js',source)
    _, _, prefix_hash = support(api,markup)
    provenance = {**runtime,'protocol':VERSION,'interaction_generation':'typed_runtime_compiled',
                  'business_logic_generated_by_compiler':False,
                  'view_spec':data,
                  'view_spec_sha256':sha256(_json(data).encode()).hexdigest(),
                  'runtime_support_sha256':prefix_hash,'compiled_sha256':sha256(source.encode()).hexdigest(),
                  'browser_executed':False,'human_source_review_required':True}
    return source, provenance


def generate(call, plan, markup):
    if not selected(plan):
        raise ProviderError('Typed frontend views require explicit selection in the approved design')
    api = approved_api(plan)
    schema = schema_for(api,markup)
    context = {'requirements':plan['requirements'],'design':plan['design'].split(API_MARKER)[0],
               'view_contract':generation_context(api,markup)}
    result = call('Development','custom_frontend_views',schema,context,
                  'Produce only the typed domain presentation data, never JavaScript. Copy exactly the supplied '
                  'view keys and response field keys. Write concise original labels, units and messages appropriate '
                  'to the approved users, idea and page language. Spell boolean outcomes as user-facing words. '
                  'Do not invent calculations, business actions, endpoint names, defaults or fields. '
                  'The platform compiles reviewed interaction from this data. Return JSON only.')
    source, provenance = compile_view(result,api,markup)
    return SourceFile(path='static/app.js',content=source), provenance
