"""Opt-in AI-authored prototype logic/UI, with a trusted WSGI envelope and source review gate."""
import ast
from hashlib import sha256
from html.parser import HTMLParser
import json
import re
from typing import Literal

from pydantic import Field, create_model

from app.schemas import CodeOutput, Documentation, SourceFile, StrictModel
from app.providers import ProviderError

AUTHORED = ('domain.py', 'static/index.html', 'static/style.css', 'static/app.js')
FILE_HINTS = {
    'domain.py':'Implement pure Python handle(method,path,values,state); no filesystem, typing or HTTP framework imports. Import only the modules this file actually uses, one per line, without aliases (for example: import math). Validate finite numbers and domain boundaries explicitly: for a number use value=float(text) inside try/except ValueError, then accept only math.isfinite(value) and the declared bounds (never compare value != value as a validity test); for an integer use int(text) inside try/except ValueError so "1.5" and "" are rejected. Check each rule with one real valid example before returning 400. The envelope persists the original mutable state dictionary separately from the returned response payload. On successful writes, mutate that original dictionary in place with state[key]=value or state.update(...). Rebinding state or returning a new dictionary as the response does not persist it. Return only (status, payload); rejected inputs must preserve the previous state.',
    'static/index.html':'Return only the HTML page. Load static/style.css and static/app.js. Absolutely no inline style attributes, style tags, event attributes or inline scripts. The permitted meta tags are charset and viewport only: omit description, theme-color, http-equiv and refresh metadata. Do not invent favicon, manifest, image-file or icon routes; the fixed runtime serves only this HTML, static/style.css and static/app.js. Build decoration from semantic HTML and the external CSS.',
    'static/style.css':'Return only CSS. Use original colours, responsive rules, focus states, system fonts and readable contrast. Use CSS gradients, borders and shapes for decoration. No url() anywhere, including local image, SVG, data or font URLs; no @import, external fonts or expression(). Do not refer to unprovided image/icon files.',
    'static/app.js':'Return only JavaScript. Use DOM createElement/textContent, not innerHTML or HTML template strings. Use the exact previously generated DOM IDs and Python API keys. Show response errors and restore persisted state.',
}
PATHS = {'app.py', *AUTHORED, 'tests/test_app.py', 'CUSTOM_BUILD.json'}
IMPORTS = {'math', 'json', 'datetime', 'decimal', 'random', 'collections', 'itertools', 'statistics', 'fractions', 're', 'io', 'pytest', 'app', 'domain'}

ENVELOPE = '''"""Reviewed standard-library WSGI envelope; domain behavior is AI-authored."""
import json
from pathlib import Path
from urllib.parse import parse_qs
from domain import handle
BASE = Path(__file__).resolve().parent
STATE = Path('state.json')
ASSETS = {'/':('static/index.html','text/html'), '/static/app.js':('static/app.js','application/javascript'), '/static/style.css':('static/style.css','text/css')}
def application(environ, start_response):
    method, path = environ.get('REQUEST_METHOD','GET'), environ.get('PATH_INFO','/')
    try:
        if method == 'GET' and path in ASSETS:
            filename, mime = ASSETS[path]
            status, body = 200, (BASE / filename).read_bytes()
        elif path.startswith('/api/') and method in {'GET','POST'}:
            size = int(environ.get('CONTENT_LENGTH','0') or '0')
            if size < 0 or size > 16000: raise ValueError('Form exceeds supported size')
            query = environ.get('QUERY_STRING','') if method == 'GET' else environ['wsgi.input'].read(size).decode('utf-8')
            values = {k:v[-1] for k,v in parse_qs(query,keep_blank_values=True).items()}
            state = json.loads(STATE.read_text(encoding='utf-8')) if STATE.exists() else {}
            status, payload = handle(method, path, values, state)
            if not isinstance(status,int) or not 200 <= status <= 499: raise ValueError('Invalid domain response')
            serialized = json.dumps(state,ensure_ascii=False)
            if len(serialized.encode()) > 90000: raise ValueError('Demo state limit reached')
            body, mime = json.dumps(payload,ensure_ascii=False).encode(), 'application/json'
            if method == 'POST' and 200 <= status < 300: STATE.write_text(serialized,encoding='utf-8')
        else:
            status, mime, body = 404, 'application/json', b'{"error":"Not found"}'
    except (ValueError, TypeError, KeyError, UnicodeError):
        status, mime, body = 400, 'application/json', b'{"error":"Invalid request; valid data preserved"}'
    labels={200:'OK',201:'Created',204:'No Content',400:'Bad Request',404:'Not Found',409:'Conflict',422:'Unprocessable Entity'}
    start_response(str(status)+' '+labels.get(status,'Response'), [('Content-Type',mime+'; charset=utf-8'),('Cache-Control','no-store')])
    return [body]
'''

CONTRACT = '''AI-authored custom web prototype. Write subject-specific logic and UI, not a renamed CRUD fixture.
Use exactly domain.py, static/index.html, static/style.css and static/app.js. The platform supplies app.py.
domain.py exports handle(method, path, values, state) returning (HTTP_status, payload), where payload is a
plain Python dict such as (200, {'total': 3}). The envelope serializes it: never call json.dumps on a payload.
values maps strings to strings; state is a mutable JSON dictionary, initially {}. Initialize missing keys.
The reviewed WSGI envelope handles /api/*, reads URL-encoded forms, and persists state on successful POST.
GET must not depend on persistence from a previous GET. Invalid requests return 400/404/409 and preserve valid data.
Define a compact explicit API and keep frontend routes/payload/response keys EXACTLY consistent with domain.py.
Use standard-library pure domain logic only; no OS/process/network/file/reflection/dynamic code access.
Imports allowed in domain.py: math,json,datetime,decimal,random,collections,itertools,statistics,fractions,re.
HTML loads static/style.css and static/app.js using external local tags; no inline scripts/styles/event handlers.
JavaScript uses DOM createElement/textContent, never innerHTML/eval/import or external URLs.
Use fetch('api/ROUTE') with URL-encoded forms (URLSearchParams), not JSON request bodies or /api absolute paths.
POST: fetch('api/ROUTE', {method: 'POST', body: params}). GET with fields: fetch('api/ROUTE?' + params).
Use relative assets (static/...), relative API URLs (api/...), semantic labels, keyboard/mobile support and visible errors.
No parent/top/opener access, window.open, location changes, cookies, workers, external services or downloads of packages.
No accounts, payments, uploads, notifications or production hosting. At most 8000 characters per authored file.
Quality writes independent real WSGI tests. Browser JavaScript requires separate explicit source review after passing tests.
'''


def plan_findings(plan):
    """Fixed envelope contradictions, not a claim to understand arbitrary business requirements."""
    parts = [plan['design'], *plan.get('assumptions', []), *[r['acceptance'] for r in plan['requirements']]]
    findings = []
    if any(re.search(r'\b(?:GET|POST)\s+/(?!api/)[a-zA-Z]', part) for part in parts):
        findings.append('Custom API paths must begin /api/ to reach the reviewed Python envelope; revise the conflicting route descriptions.')
    positive_parts = [re.sub(r'\b(?:no|not|without|never)\s+(?:use\s+)?(?:localStorage|browser storage)(?:\s+persistence)?', '', part, flags=re.I) for part in parts]
    if any(re.search(r'(?:state|persist\w*)[^.\n]{0,140}(?:localStorage|browser storage)|(?:localStorage|browser storage)[^.\n]{0,100}persist\w*',part,re.I) for part in positive_parts):
        findings.append('Persist canonical domain state through the Python JSON store, not browser localStorage; revise the conflicting storage design.')
    return findings


class SourceReview(StrictModel):
    ready: bool
    requirement_ids: list[str] = Field(min_length=1, max_length=20)
    blockers: list[str] = Field(default_factory=list, max_length=8)
    pending_browser_checks: list[str] = Field(default_factory=list, max_length=8)


def separate_pending_browser_checks(review: SourceReview) -> SourceReview:
    """Remove an exact duplicated checklist, while retaining every other review finding."""
    if not review.pending_browser_checks or not all(item.strip() for item in review.pending_browser_checks):
        return review
    checklist = ', '.join(review.pending_browser_checks).casefold()
    repeated = {prefix + checklist for prefix in ('pending browser checks: ', 'pending browser checks for ')}
    blockers = [item for item in review.blockers if item.strip().casefold().removesuffix('.') not in repeated
                and item.strip().casefold() not in repeated]
    if len(blockers) == len(review.blockers):
        return review
    return review.model_copy(update={'blockers': blockers, 'ready': not blockers})


def file_schema(path):
    return create_model('AuthoredFile', __base__=SourceFile, path=(Literal[path], ...),
                        content=(str, Field(min_length=20, max_length=8000)))


def fingerprint(records):
    return sha256(json.dumps({item['path']:item['sha256'] for item in records}, sort_keys=True).encode()).hexdigest()


class PolicyViolation(ValueError):
    """Only fixed project-authored messages, safe to put into bounded correction feedback."""


class RejectedSource(ProviderError):
    def __init__(self, message, files):
        super().__init__(message)
        self.files = files


class AssetHTML(HTMLParser):
    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag in {'iframe','object','embed','base','meta','style'} and not (tag == 'meta' and set(values) <= {'charset','name','content'} and values.get('name','viewport') == 'viewport'):
            raise PolicyViolation('Unsupported HTML capability; use external local scripts/styles only')
        if any(name.startswith('on') or name == 'style' for name in values):
            raise PolicyViolation('Inline browser code/style is not permitted; move it to static/app.js or static/style.css')
        for name in ('src','href','action'):
            value = values.get(name, '')
            if value.startswith(('/', '\\')) or ':' in value or value.startswith('//') or '..' in value:
                raise PolicyViolation('Only local relative assets and links are permitted')
        if tag == 'script' and values.get('src') != 'static/app.js':
            raise PolicyViolation('Only static/app.js is permitted as the script entry point')
        self.script = tag == 'script'

    def handle_endtag(self, tag):
        self.script = False

    def handle_data(self, data):
        if getattr(self, 'script', False) and data.strip():
            raise PolicyViolation('Inline scripts are not permitted')


TEST_IMPORTS_HINT = ('. Tests may import only io, json, pytest, urllib.parse, app and the domain.py modules; '
                     'never os, sys, tempfile, pathlib or subprocess. Use the pytest tmp_path fixture with '
                     'monkeypatch.chdir(tmp_path) for an empty working directory')
DEGENERATE = ('Output repeated the same text or produced an extremely long line; write the file again from scratch '
              'with short lines and import each allowed module at most once')


def degenerate(content):
    """Runaway Python generation: a very long line, or one short phrase repeated many times on a line."""
    for line in content.splitlines():
        if len(line) > 600:
            return True
        parts = [part.strip() for part in line.split(',') if part.strip()]
        if len(parts) >= 12 and len(set(parts)) * 3 < len(parts):
            return True
    return False


INLINE_STYLE = re.compile(r'(<[A-Za-z][^<>]*?)\s+style\s*=\s*("[^"]*"|\'[^\']*\')', re.S)


def strip_inline_styles(html):
    """Remove inline style attributes the policy forbids; `display:none` becomes the equivalent `hidden` attribute.

    Styling belongs in static/style.css. Removing a declaration is cosmetic; hiding is preserved because it
    changes what users see. Event handler attributes and <style> blocks are not touched and still fail screening.
    """
    def replace(match):
        hidden = re.search(r'display\s*:\s*none', match.group(2), re.I) and not re.search(r'\shidden\b', match.group(1), re.I)
        return match.group(1) + (' hidden' if hidden else '')
    previous = None
    while previous != html:
        previous, html = html, INLINE_STYLE.sub(replace, html)
    return html


ROOT_RELATIVE = re.compile(r'(\s(?:src|href|action)\s*=\s*)(["\'])/(?![/\\])([^"\':]*)\2', re.I)


def relative_local_paths(html):
    """Rewrite root-relative local paths (/api/x, /static/y) to the relative form previews require.

    Previews serve each app under a session prefix, so a leading slash would escape it. Absolute URLs, `//`
    and anything with a scheme are left unchanged and still fail screening.
    """
    return ROOT_RELATIVE.sub(lambda m: m.group(1) + m.group(2) + m.group(3) + m.group(2), html)


DOMAIN_MODULES = frozenset({'math', 'json', 'datetime', 'decimal', 'random', 'collections', 'itertools',
                            'statistics', 'fractions', 're'})


def add_missing_imports(content):
    """Add allowed standard-library imports that domain.py uses as module.attribute but never imports.

    A forgotten `import math` otherwise wastes a full Docker test and a repair. Only allowed modules qualify,
    a local name that shadows the module is respected, and the added lines carry a visible platform comment.
    """
    try:
        tree = ast.parse(content)
    except SyntaxError:
        return content
    bound = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            bound.update((alias.asname or alias.name).split('.')[0] for alias in node.names)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            bound.add(node.name)
        elif isinstance(node, ast.arg):
            bound.add(node.arg)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            bound.add(node.id)
        elif isinstance(node, ast.ExceptHandler) and node.name:
            bound.add(node.name)
    used = {node.value.id for node in ast.walk(tree)
            if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)}
    missing = sorted((used & DOMAIN_MODULES) - bound)
    if not missing:
        return content
    return ('# Platform added missing standard-library import(s) used below.\n'
            + ''.join(f'import {name}\n' for name in missing) + content)


def validate_piece(path, content):
    if path not in {*AUTHORED, 'tests/test_app.py'} or len(content) > 8000:
        raise ProviderError('Custom file exceeds its fixed path or source allowance.')
    try:
        if path in {'domain.py', 'tests/test_app.py'} and degenerate(content):
            raise PolicyViolation(DEGENERATE)
        if path in {'domain.py', 'tests/test_app.py'}:
            try:
                tree = ast.parse(content)
            except SyntaxError as error:
                raise PolicyViolation(f'Python syntax error at line {int(error.lineno or 0)}; return complete valid Python') from None
            if path == 'domain.py' and not any(isinstance(node, ast.FunctionDef) and node.name == 'handle'
                    and len(node.args.args) == 4 for node in tree.body):
                raise PolicyViolation('Missing domain handle(method, path, values, state) interface')
            if path == 'tests/test_app.py':
                if not any(isinstance(node, ast.FunctionDef) and node.name.startswith('test_') for node in tree.body):
                    raise PolicyViolation('Acceptance tests are required')
                if not any(isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == 'application'
                           for node in ast.walk(tree)) or not any(isinstance(node, ast.Assert) for node in ast.walk(tree)):
                    raise PolicyViolation('Tests must call the real WSGI interface and assert expected behavior')
            for node in ast.walk(tree):
                modules = [alias.name for alias in node.names] if isinstance(node, ast.Import) else [node.module or ''] if isinstance(node, ast.ImportFrom) else []
                # Tests may URL-encode forms with urllib.parse only; urllib.request and other submodules stay blocked.
                roots = [m.split('.')[0] for m in modules if not (path == 'tests/test_app.py' and m == 'urllib.parse')]
                if any(root not in IMPORTS or (path == 'domain.py' and root in {'pytest','app','domain','io'}) for root in roots):
                    raise PolicyViolation('Unsupported import; use only the modules listed in the contract'
                                          + (TEST_IMPORTS_HINT if path == 'tests/test_app.py' else ''))
                if isinstance(node, ast.Attribute) and node.attr.startswith('__'):
                    raise PolicyViolation('Reflection is not permitted')
                if path == 'domain.py' and isinstance(node, ast.Return) and isinstance(node.value, ast.Tuple) and len(node.value.elts)==2:
                    payload=node.value.elts[1]
                    if isinstance(payload,ast.Call) and isinstance(payload.func,ast.Attribute) and isinstance(payload.func.value,ast.Name) and payload.func.value.id=='json' and payload.func.attr=='dumps':
                        raise PolicyViolation('Return a Python JSON value as payload, not json.dumps; the envelope serializes the response')
                if path == 'tests/test_app.py' and (isinstance(node, (ast.FunctionDef, ast.ClassDef)) and node.name in {'application', 'handle'}
                        or isinstance(node, ast.Attribute) and node.attr in {'setattr', 'setitem', 'delattr', 'delitem', 'setenv'}):
                    raise PolicyViolation('Tests must not replace domain behavior')
                if isinstance(node, ast.Name) and node.id in {'open','exec','eval','compile','__import__','getattr','setattr','globals','locals','vars','input','breakpoint'}:
                    raise PolicyViolation('Dynamic or host access is not permitted')
        if path == 'static/index.html':
            html = AssetHTML()
            html.feed(content)
            if not all(value in content for value in ('static/app.js','static/style.css')):
                raise PolicyViolation('Missing static/app.js or static/style.css entry point')
        if path == 'static/app.js' and re.search(r'https?://|[\'"`]//|\b(?:eval|Function|WebSocket|EventSource|XMLHttpRequest)\s*\(|\bimport\s*\(|innerHTML|outerHTML|document\.write|document\.cookie|sendBeacon|serviceWorker|window\.open|\b(?:parent|top|opener)\s*[.\[]|\blocation(?:\.href)?\s*=', content):
            raise PolicyViolation('Use createElement/textContent and replaceChildren to clear content, even for empty strings; no innerHTML, dynamic code, remote or parent access')
        if path == 'static/app.js' and re.search(r'\bfetch\s*\(\s*[\'"`]/',content):
            raise PolicyViolation('Use relative fetch URLs such as api/scale, never root-relative /api/scale; preview routes have a session prefix')
        if path == 'static/style.css' and re.search(r'@import|expression\s*\(|https?://|url\s*\(', content, re.I):
            raise PolicyViolation('Use local CSS without imports, URLs or expressions')
    except PolicyViolation as error:
        raise ProviderError('Custom source policy: '+path+': '+str(error)+'. No execution was allowed.') from None
    except (ValueError, SyntaxError, RecursionError, TypeError):
        raise ProviderError('Custom source policy: '+path+': invalid syntax or shape. No execution was allowed.') from None


def validate_sources(files, *, require_tests=True, plan=None):
    contents = {item.path:item.content for item in files}
    try:
        protocol=json.loads(contents.get('CUSTOM_BUILD.json','{}')).get('version')
    except (ValueError,AttributeError):
        raise ProviderError('Custom source has invalid provenance metadata.') from None
    if protocol=='custom-web-api-v2':
        from app.custom_v2 import validate_v2
        validate_v2(files,plan)
        return
    expected = PATHS if require_tests else PATHS - {'tests/test_app.py'}
    if set(contents) != expected or len(files) != len(expected) or contents['app.py'] != ENVELOPE:
        raise ProviderError('Custom source must retain the exact reviewed envelope and fixed file set.')
    try:
        metadata = json.loads(contents['CUSTOM_BUILD.json'])
        if metadata.get('version') != 'custom-web-v1' or metadata.get('generation') != 'ai_authored':
            raise ValueError('Invalid provenance')
    except (ValueError, TypeError, AttributeError):
        raise ProviderError('Custom source has invalid provenance metadata.') from None
    for path in (*AUTHORED, 'tests/test_app.py') if require_tests else AUTHORED:
        validate_piece(path, contents[path])


def generate_custom(call, context):
    files = [SourceFile(path='app.py', content=ENVELOPE)]
    correction_used = False
    for path in AUTHORED:
        task = {key:context[key] for key in ('plan', 'repair_attempt', 'quality') if key in context}
        previous = next((f for f in context.get('current_files', []) if f['path'] == path), None)
        if previous:
            task['previous_file'] = previous
        source = call('Development', 'custom_source', file_schema(path),
                      {**task, 'target_file':path, 'generated_files':[f.model_dump() for f in files if f.path != 'app.py']},
                      CONTRACT + '\n'+FILE_HINTS[path]+'\nReturn only the requested complete file. Use the supplied earlier files as the immutable API/DOM contract. Correct the reported Quality failure when repairing. Return JSON.')
        try:
            validate_piece(path, source.content)
        except ProviderError as error:
            if correction_used:
                raise RejectedSource(str(error), files+[SourceFile(path=source.path,content=source.content)]) from None
            correction_used = True
            source = call('Development', 'custom_source_correction', file_schema(path),
                          {**task,'target_file':path,'source_policy_finding':str(error),
                           **({'previous_file':source.model_dump()} if DEGENERATE not in str(error) else {}),
                           'generated_files':[f.model_dump() for f in files if f.path != 'app.py']},
                          CONTRACT+'\nCorrect this one file using only the fixed source-policy finding. Keep the approved behavior and earlier API/DOM contracts. Return the complete requested file as JSON.')
            try:
                validate_piece(path, source.content)
            except ProviderError as error:
                raise RejectedSource(str(error), files+[SourceFile(path=source.path,content=source.content)]) from None
        files.append(SourceFile(path=source.path, content=source.content))
    files.append(SourceFile(path='CUSTOM_BUILD.json', content=json.dumps({'version':'custom-web-v1', 'generation':'ai_authored',
        'requirement_ids':[r['id'] for r in context['plan']['requirements']], 'boundary':'Trusted WSGI envelope; AI-authored domain/UI; explicit browser-source review required'}, indent=2)))
    validate_sources(files, require_tests=False)
    return CodeOutput(files=files, requirement_ids=[r['id'] for r in context['plan']['requirements']])


def prepare_tests(call, context, output):
    schema = create_model('CustomAcceptanceTests', __base__=file_schema('tests/test_app.py'),
                          requirement_ids=(list[str], Field(min_length=1, max_length=20)))
    result = call('Quality', 'custom_tests', schema,
                  {'plan':context['plan'], 'files':[f.model_dump() for f in output.files]}, CONTRACT + '''
You are Quality writing independent acceptance tests, not Development. Return only tests/test_app.py.
Import application from app. Call the actual WSGI application with io.BytesIO, method/path/query,
URL-encoded POST bytes and captured start_response. Use pytest tmp_path + monkeypatch.chdir.
Test every approved requirement using independent expected values, successful and invalid inputs,
and persistence across calls. Never redefine application/handle or mock domain behavior.
Return every approved requirement ID exactly once in requirement_ids. Use REQ IDs in test names/comments.
Use io,json,pytest and from app import application only. No pathlib, OS access, sockets or packages.
Do not assume Flask/test clients or unsupported endpoints. JSON only.''')
    ids = [r['id'] for r in context['plan']['requirements']]
    if set(result.requirement_ids) != set(ids) or len(result.requirement_ids) != len(ids):
        raise ProviderError('Quality acceptance tests must trace every approved requirement exactly once.')
    output.files.append(SourceFile(path=result.path, content=result.content))
    validate_sources(output.files)
    return output


def document_custom(call, context, documentation_prompt):
    from app.frontend_engineering import review
    contents = {file['path']:file['content'] for file in context['files']}
    context = {**context, 'frontend_engineering_review':review(contents)}
    build = json.loads(contents.get('CUSTOM_BUILD.json', '{}'))
    typed=build.get('frontend_interaction',{}).get('generation')=='typed_runtime_compiled'
    if typed:
        context={**context,'frontend_interaction_note':'Development supplied typed domain labels/messages. '
                 'Reviewed project code compiled JavaScript rendering and interaction, not business formulas. '
                 'Domain Python, HTML and CSS remain AI-authored. Browser and human acceptance remain pending.'}
    has_api_contract = 'API_CONTRACT.json' in contents
    test_scope_note = ''
    if has_api_contract:
        from app.custom_api import CustomAPI
        from app.quality_cases import independent_cases

        contract = CustomAPI.model_validate_json(contents['API_CONTRACT.json'])
        cases = independent_cases(contents['tests/test_app.py'])
        context={**context,'files':[f for f in context['files'] if f['path'] not in {'app.py','tests/test_api_contract.py'}],
                 'trusted_runtime_note':'Exact reviewed API envelope and immutable approved-case harness verified by the controller. Backend checks are executed; browser targets remain planned until separate browser evidence exists.',
                 'backend_test_suites':[
                     {'file':'tests/test_api_contract.py','role':'runs all ordered cases from API_CONTRACT.json',
                      'case_count':len(contract.cases)},
                     {'file':'tests/test_app.py','role':'runs additional independent Quality checks',
                      'case_count':len(cases) if cases is not None else None},
                 ]}
        test_scope_note = (
            '\nUse backend_test_suites with tested_checkpoint. The controller verifies the approved-case harness '
            'in tests/test_api_contract.py, which runs every approved case in sequence. tests/test_app.py adds '
            'independent checks with its own inputs and expectations. Evaluate coverage across the two suites. '
            'Their case counts can differ. Each ordered sequence can be reported as a single passing pytest item.'
        )
    recovery_note=('\nThe previous_consistency_review contains diagnostic feedback only. Correct inaccurate guide text against '
                   'the actual unchanged tested source and approved plan. If a blocker is in the source behavior, keep it '
                   'unresolved; do not invent a source fix, successful browser checks or human approval.'
                   if context.get('previous_consistency_review') else '')
    draft = call('Quality', 'documentation', Documentation, context, documentation_prompt+test_scope_note+recovery_note)
    developer = ('# Developer guide\n\nAI-authored domain.py, static/index.html and static/style.css implement the approved idea. '
                 'static/app.js compiles Development-authored typed labels/messages through the reviewed interaction runtime, without business formulas. '
                 if typed else '# Developer guide\n\nAI-authored domain.py and static/index.html, app.js, style.css implement the approved idea. ')
    developer += 'app.py is the reviewed standard-library WSGI envelope. domain.handle(method,path,values,state) defines the API; URL-encoded forms are supported. '
    developer += 'state.json persists in the writable working directory. Preview data is temporary. Never run generated Python on the host. '
    test_paths = 'tests/test_api_contract.py tests/test_app.py' if has_api_contract else 'tests/test_app.py'
    developer += f'Use AI Agent Team isolated Docker preview after source review. Run tests inside the sandbox with `python -m pytest {test_paths} -q`. '
    developer += 'No external services, accounts, real payments or production hosting. Review USER_GUIDE.md and the actual source for domain-specific actions.\n\n'
    developer += '\n'.join(r['id'] + ': ' + r['description'] for r in context['plan']['requirements'])
    if has_api_contract:
        developer+='\n\nAPI_CONTRACT.json contains approved backend examples and separate planned browser targets. Backend tests do not prove accessibility, layout or interactive browser acceptance; those require separate recorded browser checks.'
    guides = Documentation(user_guide=draft.user_guide, developer_guide=developer)
    review = call('Quality', 'custom_quality_review', SourceReview, {**context, 'final_guides':guides.model_dump()},
                  CONTRACT + '\nYou are Quality reviewing source/test/guide CONSISTENCY before browser preview is authorized. '
                  'Check concrete source/API/guide mismatches, error handling and invented commands. '
                  'Use tested_checkpoint as the recorded execution result for the exact source you received. '
                  'For each blocker identify the file or guide and the exact code expression, rule or claim that conflicts. '
                  'A passing test does not rule out an uncovered defect. If you claim tested Python or its test data '
                  'could not parse or every valid request fails, reconcile that claim with the executed results first. '
                  'Trace intermediate operations and actual types before attributing an error to an expression. '
                  'Browser execution, layout, keyboard and physical-device checks are expected to be pending at this stage: '
                  'record them in pending_browser_checks, not blockers merely because they have not executed. '
                  'If your only concerns are pending browser checks, return ready=true and blockers=[]. '
                  'Never repeat pending_browser_checks as a summary blocker, even if the previous review did so. '
                  'A guide falsely claiming such checks passed IS a blocker. Retain actual source or guide defects in blockers. '
                  'ready=true means internally consistent source/evidence/guides only, never final acceptance or browser approval. '
                  'Return every requirement ID exactly once. Do not approve browser assets for the human. JSON only.'
                  +test_scope_note+recovery_note)
    ids = [r['id'] for r in context['plan']['requirements']]
    if not review.ready or review.blockers or set(review.requirement_ids) != set(ids) or len(review.requirement_ids) != len(ids):
        raise ProviderError('Quality requires human review of custom source/test/guide consistency. Tested source is retained; no final delivery was accepted.')
    return guides
