"""Reviewed browser support compiled only into newly requested frontend source.

This supplies transport and interaction mechanics, never domain logic or HTML.
Screening is structural, not a JavaScript security proof. Complete bytes still
require the existing source policy, tests, hashes and explicit browser review.
"""
from hashlib import sha256
from html.parser import HTMLParser
import json
import re

from app.frontend_engineering import SHARED_RESPONSE, request_recipes
from app.frontend_bindings import binding_contract
from app.providers import ProviderError

VERSION='frontend-runtime-v1'

FORM='''function bindAgentForm({form,button,status,result,request,render,messages={}}) {
  if (!form || form.tagName !== 'FORM' || !button || !status || !result || status === result)
    throw new Error('Use an actual form, button, and separate status and result elements.');
  let pending=false;
  const submit=async event => {
    event.preventDefault();
    if (pending || button.disabled || !form.reportValidity()) return;
    pending=true; button.disabled=true; form.setAttribute('aria-busy','true');
    status.setAttribute('role','status'); status.textContent=messages.pending || 'Working…';
    try {
      const data=await request(Object.fromEntries(new FormData(form)));
      await render(data,result);
      status.textContent=messages.success || 'Done.';
    } catch (error) {
      status.setAttribute('role','alert');
      status.textContent=error instanceof Error ? error.message : (messages.error || 'Unable to complete the action.');
    } finally {
      pending=false; button.disabled=false; form.setAttribute('aria-busy','false');
    }
  };
  form.addEventListener('submit',submit);
  return () => form.removeEventListener('submit',submit);
}
async function restoreAgentState(request,render,status,result) {
  if (!status || !result || status === result)
    throw new Error('Use separate status and result elements for state restoration.');
  try {
    const data=await request();
    const values=data && typeof data === 'object' ? Object.values(data) : [];
    if (!(values.length > 0 && values.every(value => value === null))) await render(data,result);
    status.setAttribute('role','status'); status.textContent='';
    return data;
  } catch (error) {
    status.setAttribute('role','alert');
    status.textContent=error instanceof Error ? error.message : 'Unable to restore saved data.';
    return null;
  }
}'''


ACTION = '''function createAgentAction(ids,request) {
  let dispose;
  return function bind(render,messages={}) {
    if (dispose) dispose();
    let unbind,form,reset;
    const mount=() => {
      form=document.getElementById(ids.form);
      const button=document.getElementById(ids.button);
      const status=document.getElementById(ids.status);
      const result=document.getElementById(ids.result);
      unbind=bindAgentForm({form,button,status,result,request,render,messages});
      reset=event => {
        if (form.getAttribute('aria-busy') === 'true') { event.preventDefault(); return; }
        if (event.defaultPrevented) return;
        status.textContent=''; result.textContent=''; status.setAttribute('role','status');
      };
      form.addEventListener('reset',reset);
    };
    dispose=() => {
      document.removeEventListener('DOMContentLoaded',mount);
      if (unbind) unbind();
      if (form && reset) form.removeEventListener('reset',reset);
    };
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded',mount,{once:true});
    else mount();
    return dispose;
  };
}'''


REQUIRED_LIST_NAME = '''function validateListName(form, status, name) {
  const input = form.elements.namedItem(name);
  const report = event => {
    if (!input || (event.type === 'invalid' && event.target !== input) || input.value.trim()) return;
    event.preventDefault();
    event.stopImmediatePropagation();
    status.setAttribute('role', 'alert');
    status.textContent = document.documentElement.lang.toLowerCase().split('-')[0] === 'ar'
      ? 'أدخل اسم المهمة.' : 'Enter a name.';
    input.focus();
  };
  form.addEventListener('invalid', report, true);
  form.addEventListener('submit', report, true);
  return () => {
    form.removeEventListener('invalid', report, true);
    form.removeEventListener('submit', report, true);
  };
}'''


def list_refresh(api):
    """Find a single parameterless list read that changes after an approved write."""
    if len(api.endpoints) != 2:
        return None
    writes = [endpoint for endpoint in api.endpoints if endpoint.method == 'POST']
    reads = [(index, endpoint) for index, endpoint in enumerate(api.endpoints)
             if endpoint.method == 'GET' and not endpoint.request]
    if len(writes) != 1 or len(reads) != 1:
        return None
    index, read = reads[0]
    write = writes[0]
    list_fields = {field.name for field in read.response if field.type == 'array'}
    if len(list_fields) != 1 or len(read.response) != 1 or list_fields & {
        field.name for field in write.response
    }:
        return None
    field = next(iter(list_fields))
    previous = None
    saved = False
    for case in api.cases:
        if case.status >= 300:
            continue
        if case.method == 'POST' and case.path == write.path:
            saved = True
        if case.method == 'GET' and case.path == read.path:
            current = case.expected.get(field)
            if isinstance(current, list):
                if saved and previous is not None and current != previous:
                    return f'requestRoute{index}'
                previous = current
            saved = False
    return None


def support(api, markup=None, *, indexed_actions=True, refresh_list=True, validate_name=True, booking=False,
            list_check=None, legacy_response=False):
    share_response = (markup is not None and not booking and not legacy_response
                      and sum(endpoint.method == 'POST' for endpoint in api.endpoints) > 1)
    recipes=request_recipes(api, booking=booking, shared_response=share_response)
    source='\n\n'.join([item['source'] for item in recipes]+[FORM])+'\n'
    names=[item['function'] for item in recipes]+['bindAgentForm','restoreAgentState']
    if share_response:
        source = SHARED_RESPONSE + '\n\n' + source
        names.insert(0, 'requestAgentResponse')
    version=VERSION
    if markup is not None:
        bindings=binding_contract(markup,api)
        refresh = list_refresh(api) if indexed_actions and refresh_list else None
        write = next((endpoint for endpoint in api.endpoints if endpoint.method == 'POST'), None)
        name = list_check.field if list_check else None
        if not name and refresh and validate_name and len(write.request) == 1:
            field = write.request[0]
            if field.name == 'task_name' and field.type == 'string' and field.required and not field.nullable:
                name = field.name
        action_source = ACTION
        if name:
            validation_source = REQUIRED_LIST_NAME
            if list_check:
                validation_source = validation_source.replace(
                    "document.documentElement.lang.toLowerCase().split('-')[0] === 'ar'\n"
                    "      ? 'أدخل اسم المهمة.' : 'Enter a name.'",
                    json.dumps(list_check.blank_message, ensure_ascii=False))
            source += '\n' + validation_source + '\n'
            names.append('validateListName')
            action_source = (ACTION.replace('ids,request)', 'ids,request,name)')
                             .replace('let unbind,form,reset;', 'let unbind,removeValidation,form,reset;')
                             .replace('      unbind=bindAgentForm',
                                      '      removeValidation=validateListName(form,status,name);\n      unbind=bindAgentForm')
                             .replace('      if (unbind) unbind();',
                                      '      if (unbind) unbind();\n      if (removeValidation) removeValidation();'))
        source += '\n' + action_source + '\n'
        names.append('createAgentAction')
        for action in bindings['actions']:
            ids={key:action[key] for key in ('form','button','status','result')}
            request = action['request_function']
            if booking:
                request = f'async values => {{ await {request}(values); return values.time; }}'
            elif refresh:
                request = f'async values => {{ await {request}(values); return {refresh}(); }}'
            validation_name = name if not list_check or action.get('path') == list_check.route else None
            validation = ',' + json.dumps(validation_name) if name else ''
            source+=f"const {action['function']}=createAgentAction({json.dumps(ids)},{request}{validation});\n"
            names.append(action['function'])
        if indexed_actions:
            source+='const compiled_frontend_runtime={bindings:{actions:['+','.join(
                action['function'] for action in bindings['actions'])+']}};\n'
            names.append('compiled_frontend_runtime')
        version='frontend-runtime-v3' if indexed_actions else 'frontend-runtime-v2'
    digest=sha256(source.encode()).hexdigest()
    interaction = 'Platform booking interaction' if booking else 'AI-authored application interaction follows.'
    prefix=f'// {version}: project-authored browser support; sha256={digest}\n'+source+f'\n// {interaction}\n'
    return prefix,names,digest


def contract(api, markup=None, *, list_check=None):
    prefix,names,digest=support(api,markup,list_check=list_check)
    budget=8000-len(prefix)
    if budget<500:
        raise ProviderError('Approved API leaves insufficient bounded source space for frontend interaction; narrow the contract')
    result={'version':VERSION if markup is None else 'frontend-runtime-v3','helper_names':names,'prefix_sha256':digest,'authored_character_budget':budget,
        'availability':'The platform prepends these real helper implementations to this NEW source before validation. Do not copy, define, assign or shadow their names. No other helper is preloaded.',
        'request_functions':[{'name':f'requestRoute{i}','method':e.method,'path':e.path,
            'request_names':[f.name for f in e.request],'response_names':[f.name for f in e.response]} for i,e in enumerate(api.endpoints)],
        'form_binding':'bindAgentForm({form,button,status,result,request:requestRouteN,render:(data,result)=>{...},messages:{pending,success,error}}). Supply actual DOM elements; status and result must differ. The helper encodes named form controls, prevents duplicate submits and preserves input/results after request errors.',
        'initial_state':'For an approved GET state route with no fields, call restoreAgentState(requestRouteN,render,status,result) once after DOM setup. This performs the GET and reports errors visibly; rendering must handle the approved empty state. No initial request is automatically invented.',
        'markup':'Use a real form with a submit button. Name its controls exactly as approved request_names; DOM IDs may differ. Provide distinct named live regions, for example <p id="status" role="status" aria-live="polite"></p> and <output id="result" aria-live="polite"></output>. Keep application-specific rendering and interactions in your own source.'}
    if markup is not None:
        result['bindings']=binding_contract(markup,api)
        result['form_binding']='Call every supplied bindActionN(render,messages) once. The matching runtime alias compiled_frontend_runtime.bindings.actions[index](render,messages) is also available in action-list order. These connect the correct form, submit button, request and feedback elements, mount after DOM readiness, and handle native reset. Write only the domain-specific render callback and localized messages; do not call bindAgentForm or createAgentAction yourself.'
        if len(result['bindings']['actions'])==1:
            action=result['bindings']['actions'][0]
            result['state_restore_examples']=[
                'restoreAgentState(requestRoute'+str(i)+',render,document.getElementById('
                +json.dumps(action['status'])+'),document.getElementById('+json.dumps(action['result'])+'));'
                for i,e in enumerate(api.endpoints) if e.method=='GET' and not e.request]
        refresh = list_refresh(api)
        if refresh:
            result['list_refresh'] = (
                f'After a successful write, the bound action automatically calls {refresh}. '
                'The render callback receives the GET response, just like startup. '
                'Use the same list renderer for both and never read list data from the POST reply.'
            )
    return result


def without_comments(source):
    """Mask JS comments for structural checks; preserve quoted/template literals and all source bytes separately."""
    tokens=re.compile(r'''("(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`)|//[^\r\n]*|/\*.*?\*/''',re.DOTALL)
    return tokens.sub(lambda match:match.group(0) if match.group(1) else
                      ''.join('\n' if ch=='\n' else ' ' for ch in match.group(0)),source)


def compile_js(draft,api,markup=None,*, booking=False,list_check=None):
    """Return compiled source and provenance; never transform accepted/replayed artifacts."""
    prefix,names,digest=support(api,markup,booking=booking,list_check=list_check)
    if 'frontend-runtime-' in draft:
        raise ProviderError('Do not copy the project-authored frontend runtime into the draft')
    checked=without_comments(draft)
    for name in names:
        escaped=re.escape(name)
        if re.search(r'\bfunction\s+'+escaped+r'\b|\b(?:const|let|var|class)\s+'+escaped+r'\b|(?<![\w$])'+escaped+r'\s*=(?!=|>)',checked):
            raise ProviderError('Do not define or overwrite reserved frontend helper names; call the supplied functions')
    if 'requestAgentResponse' in names and re.search(r'\brequestAgentResponse\s*\(', checked):
        raise ProviderError('Call the route-specific request helpers, not their shared response handler')
    mentioned=set(re.findall(r'\brequestRoute\d+\b',checked))
    if not mentioned<=set(names):
        raise ProviderError('Use only supplied requestRoute functions from the approved API')
    if markup is None and any(e.method=='POST' for e in api.endpoints) and not re.search(r'\bbindAgentForm\s*\(',checked):
        raise ProviderError('Connect approved write actions with the supplied bindAgentForm helper')
    if markup is not None:
        bindings=binding_contract(markup,api)
        if re.search(r'\b(?:bindAgentForm|createAgentAction)\s*\(',checked):
            raise ProviderError('Use the supplied bindAction functions; their form and request wiring is already compiled')
        if re.search(r'\bfetch\s*\(',checked):
            raise ProviderError('Use the compiled request helpers instead of defining additional fetch calls')
        action_names={action['function'] for action in bindings['actions']}
        mentioned_actions=set(re.findall(r'\bbindAction\d+\b',checked))
        indexed_actions=[int(index) for index in re.findall(r'\bcompiled_frontend_runtime\.bindings\.actions\[(\d+)\]\s*\(',checked)]
        if any(index>=len(bindings['actions']) for index in indexed_actions):
            raise ProviderError('Call every supplied bindAction function with a render callback; never invent an action index')
        called_actions={bindings['actions'][index]['function'] for index in indexed_actions}
        called_actions.update(name for name in action_names if re.search(r'\b'+re.escape(name)+r'\s*\(',checked))
        if not mentioned_actions<=action_names or called_actions!=action_names:
            raise ProviderError('Call every supplied bindAction function with a render callback; never invent an action index')
    reads={f'requestRoute{i}' for i,e in enumerate(api.endpoints) if e.method=='GET' and not e.request}
    restored=re.findall(r'\brestoreAgentState\s*\(\s*(requestRoute\d+)\s*,',checked)
    if reads and (not restored or not set(restored)<=reads):
        raise ProviderError('Restore initial state with restoreAgentState using a supplied parameterless GET function')
    if re.search(r'''\brestoreAgentState\s*\(\s*requestRoute\d+\s*,\s*[\w$]+\s*,\s*(?:['"]|[\w$]+\s*,\s*['"])''',checked):
        raise ProviderError('restoreAgentState needs real status and result DOM elements, not message strings; use the supplied state_restore_examples with document.getElementById')
    if len(prefix)+len(draft)>8000:
        raise ProviderError('Frontend draft plus reviewed support exceeds the fixed 8000-character source allowance')
    source=prefix+draft
    return source,{'version':VERSION if markup is None else 'frontend-runtime-v3','support_sha256':digest,'draft_sha256':sha256(draft.encode()).hexdigest(),
                   'compiled_sha256':sha256(source.encode()).hexdigest(),'support_characters':len(prefix),
                   'draft_characters':len(draft),'helper_names':names}


BOOKING_INTERACTION = '''const availability = document.querySelector('[data-booking-availability]');
const bookingRows = new Map();
for (const option of document.querySelectorAll('select[name="time"] option')) {
  if (!option.value) continue;
  const row = document.createElement('div');
  row.textContent = option.value + ' - متاحة';
  bookingRows.set(option.value, row);
}
availability.replaceChildren(...bookingRows.values());
bindAction0(time => {
  bookingRows.get(time).textContent = time + ' - محجوزة';
}, {pending: 'جاري الحجز…', success: 'تم حجز موعدك بنجاح.'});
'''


def authored_draft(source,api,markup=None,*, list_check=None):
    """Recover only an exact known compiled prefix for a new generation's repair input."""
    variants=[(None,True)]
    if markup is not None:
        variants.extend([(markup,True),(markup,False)])
    for original_markup,indexed_actions in variants:
        variants_to_try = ((True, True, list_check), (True, True, None), (True, False, None), (False, False, None))
        for refresh_list, validate_name, descriptor in variants_to_try:
            prefix,_,_=support(api,original_markup,indexed_actions=indexed_actions,
                               refresh_list=refresh_list,validate_name=validate_name,list_check=descriptor)
            if source.startswith(prefix):
                return source[len(prefix):]
            if 'function requestAgentResponse(' in prefix:
                legacy_prefix,_,_=support(api,original_markup,indexed_actions=indexed_actions,
                                          refresh_list=refresh_list,validate_name=validate_name,
                                          list_check=descriptor,legacy_response=True)
                if source.startswith(legacy_prefix):
                    return source[len(legacy_prefix):]
    if 'frontend-runtime-' in source:
        raise ProviderError('Previous frontend support does not match the approved API')
    return source


def validate_markup(source,api,*, booking=False):
    """Reject known unusable bindings before CSS/JS calls; no HTML mutation."""
    class Markup(HTMLParser):
        def __init__(self):
            super().__init__()
            self.forms=[]
            self.current=None
            self.regions=set()
            self.booking_choices=[]
            self.in_booking_select=False
            self.booking_availability=False
        def handle_starttag(self,tag,attributes):
            attrs=dict(attributes)
            if booking:
                if 'data-booking-availability' in attrs:
                    self.booking_availability=True
                if tag=='select' and attrs.get('name')=='time' and self.current is not None:
                    self.in_booking_select=True
                if self.in_booking_select and tag=='option' and attrs.get('value'):
                    self.booking_choices.append(attrs['value'])
            if tag=='form':
                if self.current is not None:
                    raise ProviderError('Use separate semantic forms, never nested forms')
                self.current={'names':set(),'submit':False}
                self.forms.append(self.current)
            if self.current is not None and 'disabled' not in attrs:
                kind=(attrs.get('type') or ('submit' if tag=='button' else 'text')).lower()
                if tag in {'input','button'} and kind=='submit':
                    self.current['submit']=True
                if tag in {'input','select','textarea'} and attrs.get('name') and kind not in {'submit','reset','button'}:
                    self.current['names'].add(attrs['name'])
            if attrs.get('id') and (tag=='output' or attrs.get('role') in {'status','alert'} or attrs.get('aria-live')):
                self.regions.add(attrs['id'])
        def handle_endtag(self,tag):
            if tag=='select':
                self.in_booking_select=False
            if tag=='form':
                self.current=None
    html=Markup()
    html.feed(source)
    if booking and (html.booking_choices != ['09:00','10:00','11:00'] or not html.booking_availability):
        raise ProviderError('Booking markup requires select name="time" with 09:00, 10:00 and 11:00, and a visible data-booking-availability list')
    writes=[e for e in api.endpoints if e.method=='POST']
    for endpoint in writes:
        allowed={field.name for field in endpoint.request}
        required={field.name for field in endpoint.request if field.required}
        if not any(form['submit'] and required<=form['names']<=allowed for form in html.forms):
            raise ProviderError('Every approved write action needs a real form with exact approved request names; IDs may differ from names')
    if writes and len(html.regions)<2:
        raise ProviderError('Provide separate named accessible status and result regions; never overwrite calculation results with status copy')
