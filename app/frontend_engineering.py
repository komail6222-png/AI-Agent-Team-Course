"""Deterministic Development handoffs and advisory source review. Never executes generated code."""
from hashlib import sha256
from html.parser import HTMLParser
import json

VERSION = 'frontend-engineering-v1'
GUIDANCE = '''Implement the approved audience and primary task before decoration. Respect approved visual choices.
Use a small CSS token system for colors, spacing, type, borders and focus. Prefer Grid/Flexbox and fluid sizing.
Use native semantic controls, associated labels, visible focus, logical heading order and readable error messages.
For each async action show pending/success/error states, prevent duplicate submissions and always restore controls
in finally. Check response.ok, preserve entered data on failure and do not retry a mutating POST automatically.
Use bounded request timeouts (AbortSignal.timeout with feature detection); never confuse failure with empty success.
Use the provided route-bound request recipes where suitable; connect their errors to visible UI and never retry POST.
Keep DOM IDs, request names and response names exactly aligned with the supplied contract. Keep rendering functions
separate from API actions. Prefer DocumentFragment/replaceChildren for grouped updates; avoid repeated layout reads
inside write loops, unbounded lists, polling and unnecessary animation. Support prefers-reduced-motion.
Use local system fonts, no external libraries/CDNs, and native browser APIs within the existing source policy.
Do not add business actions or alter approvals. Static review is not browser acceptance or a performance measurement.
'''


class Document(HTMLParser):
    def __init__(self):
        super().__init__()
        self.controls, self.labels, self.ids, self.statuses = [], set(), set(), []
        self.label_depth = 0
        self.lang = self.viewport = False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if attrs.get('id'):
            self.ids.add(attrs['id'])
        if tag == 'html':
            self.lang = bool(attrs.get('lang'))
        if tag == 'meta' and (attrs.get('name') or '').lower() == 'viewport':
            self.viewport = 'width=device-width' in (attrs.get('content') or '').replace(' ','')
        if tag == 'label':
            self.label_depth += 1
            if attrs.get('for'):
                self.labels.add(attrs['for'])
        if tag in {'input','select','textarea','button'}:
            self.controls.append({'tag':tag,'id':attrs.get('id',''),'name':attrs.get('name',''),
                'type':attrs.get('type') or ('submit' if tag=='button' else 'text'),
                'required':'required' in attrs,'min':attrs.get('min'),'max':attrs.get('max'),
                'wrapped_label':bool(self.label_depth),'aria_label':bool(attrs.get('aria-label') or attrs.get('aria-labelledby'))})
        if attrs.get('aria-live') or attrs.get('role') in {'status','alert'} or tag=='output':
            self.statuses.append(attrs.get('id',''))

    def handle_endtag(self, tag):
        if tag == 'label':
            self.label_depth = max(0,self.label_depth-1)


def review(contents):
    """A small conservative structural audit. Findings are fixed instructions, not conformance claims."""
    document = Document()
    document.feed(contents.get('static/index.html',''))
    css = contents.get('static/style.css','')
    findings = []
    if not document.lang:
        findings.append('Declare the page language on the html element.')
    if not document.viewport:
        findings.append('Declare a device-width viewport for responsive rendering.')
    controls = [c for c in document.controls if c['tag']!='button' and c['type'] not in {'hidden','submit','reset','button'}]
    if any(not (c['wrapped_label'] or c['aria_label'] or c['id'] in document.labels) for c in controls):
        findings.append('Give every editable control an associated label or accessible name.')
    if controls and not document.statuses:
        findings.append('Provide an accessible result or status region for form feedback.')
    if ':focus' not in css:
        findings.append('Provide visible keyboard focus styles.')
    if 'prefers-reduced-motion' not in css and any(token in css for token in ('animation:','animation-name:','transition:')):
        findings.append('Respect reduced-motion preferences when adding motion.')
    return {'version':VERSION,'scope':'advisory static source review','browser_executed':False,
        'performance_measured':False,'conformance_certified':False,'findings':findings,
        'source_hashes':{path:sha256(value.encode()).hexdigest() for path,value in sorted(contents.items()) if path.startswith('static/')},
        'browser_verification_required':['Keyboard and screen-reader behavior','Mobile layout and zoom',
            'Pending, success, empty and error states','Duplicate submission prevention','Actual responsiveness and layout stability']}


def layout_recipe(api):
    """Choose a page composition from the approved API, without inferring new actions."""
    collection = any(route.method == 'GET' and any(field.type == 'array' for field in route.response)
                     for route in api.endpoints)
    if collection and any(field.name in {'time', 'slot', 'start_time', 'appointment_time'}
                          for route in api.endpoints if route.method == 'POST' for field in route.request):
        return {'pattern': 'schedule', 'composition': 'Booking form beside a prominent agenda on desktop; stack on mobile.',
                'visual': 'Warm neutral background, teal action, time labels and clearly separated appointments.'}
    if collection:
        return {'pattern': 'list workspace', 'composition': 'Compact entry form above the list on mobile and beside the list on desktop. The list gets most of the space.',
                'visual': 'Light neutral workspace, indigo action, distinct rows and an empty state in the list.'}
    return {'pattern': 'focused tool', 'composition': 'Narrow centered page with inputs grouped together and a distinct result section below.',
            'visual': 'Soft contrasting canvas, clear primary action, emphasized result values and quiet secondary controls.'}


def brief(path, api, files):
    from app.ui_components import components
    contents = {file.path:file.content for file in files}
    document = Document()
    document.feed(contents.get('static/index.html',''))
    visual = {'layout_recipe':layout_recipe(api)} if path in {'static/index.html','static/style.css'} else {}
    return {'version':VERSION,'target':path,'constraints':'Approved plan/API and source policy take precedence.',**visual,
        'routes':[{'method':e.method,'path':e.path,'request_names':[f.name for f in e.request],
            'response_names':[f.name for f in e.response]} for e in api.endpoints],
        'dom_ids':sorted(document.ids)[:64],'controls':document.controls[:32],
        'status_regions':document.statuses[:8],
        'advisory_review':review(contents) if 'static/index.html' in contents else None,
        'request_recipes':request_recipes(api) if path=='static/app.js' else [],'ui_components':components(path)}


SHARED_RESPONSE = '''async function requestAgentResponse(load) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 60000);
  try {
    const response = await load(controller.signal);
    const data = await response.json();
    if (!response.ok) throw new Error(typeof data.error === 'string' ? data.error : 'Request failed. Please check your input.');
    return data;
  } finally { clearTimeout(timer); }
}'''


def request_recipes(api, *, booking=False, shared_response=False):
    """Reviewed native-browser library recipes, bound to approved routes; never injected into old source."""
    recipes=[]
    for index,endpoint in enumerate(api.endpoints):
        lines=[f'async function requestRoute{index}(values = {{}}) {{']
        if not shared_response:
            lines.extend(['  const controller = new AbortController();',
                          '  const timer = setTimeout(() => controller.abort(), 60000);', '  try {'])
        indent = '  ' if shared_response else '    '
        signal = 'signal' if shared_response else 'controller.signal'
        if endpoint.request or endpoint.method=='POST':
            lines.append(indent+'const params = new URLSearchParams();')
            for field in endpoint.request:
                lines.append(f'{indent}if (values.{field.name} !== undefined) params.append({json.dumps(field.name)}, String(values.{field.name}));')
        url=json.dumps(endpoint.path.removeprefix('/'))
        if endpoint.method=='GET' and endpoint.request:
            url=json.dumps(endpoint.path.removeprefix('/')+'?')+' + params'
        options=("{method: 'POST', body: params, signal: "+signal+"}" if endpoint.method=='POST'
                 else '{signal: '+signal+'}')
        if shared_response:
            lines.extend([f'  return requestAgentResponse(signal => fetch({url}, {options}));', '}'])
        else:
            lines.append(f'    const response = await fetch({url}, {options});')
            if booking and endpoint.method == 'POST' and endpoint.path == '/api/book':
                lines.append("    if (response.status === 409) throw new Error('هذه الفترة محجوزة');")
            lines.extend([
                '    const data = await response.json();',
                "    if (!response.ok) throw new Error(typeof data.error === 'string' ? data.error : 'Request failed. Please check your input.');",
                '    return data;', '  } finally { clearTimeout(timer); }', '}'])
        source='\n'.join(lines)
        recipes.append({'method':endpoint.method,'path':endpoint.path,'function':f'requestRoute{index}',
            'source':source,'sha256':sha256(source.encode()).hexdigest(),
            'usage':'Adapt inside static/app.js, connect to approved UI actions, catch errors and restore disabled controls. Do not add retries.'})
    return recipes
