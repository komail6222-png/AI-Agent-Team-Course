import io
import json
import zipfile
from hashlib import sha256

from app.frontend_engineering import brief, review, request_recipes
from app.schemas import SourceFile
from test_custom_api import api, create


HTML = '''<html lang="ar"><head><meta name="viewport" content="width=device-width, initial-scale=1"></head>
<body><form><label for="amount">Quantity</label><input id="amount" name="amount" type="number" required min="1" max="20">
<label>Factor<input id="factor"></label><button id="submit">Calculate</button></form>
<output id="result" aria-live="polite"></output></body></html>'''
CSS = ':focus-visible{outline:3px solid blue}button{transition:opacity .1s}@media(prefers-reduced-motion:reduce){button{transition:none}}'


def test_dom_handoff_preserves_controls_bounds_and_exact_approved_api():
    contract = api()
    original = contract.model_dump_json()
    result = brief('static/app.js',contract,[SourceFile(path='static/index.html',content=HTML),SourceFile(path='static/style.css',content=CSS)])
    assert result['dom_ids'] == ['amount','factor','result','submit']
    amount = next(item for item in result['controls'] if item['id']=='amount')
    assert amount['min']=='1' and amount['max']=='20' and amount['required']
    assert result['status_regions']==['result'] and result['routes'][0]['path']=='/api/scale'
    assert result['advisory_review']['findings']==[]
    assert contract.model_dump_json()==original


def test_advisory_review_finds_missing_basics_without_claiming_browser_execution():
    result = review({'static/index.html':'<input id="x"><button>Go</button>', 'static/style.css':'button{animation:spin 1s}'})
    assert len(result['findings'])==6
    assert result['browser_executed'] is result['performance_measured'] is result['conformance_certified'] is False
    assert result['source_hashes']['static/index.html']==sha256(b'<input id="x"><button>Go</button>').hexdigest()


def test_backend_only_sources_have_no_invented_form_findings():
    result = review({'domain.py':'# never execute'})
    assert result['source_hashes']=={}
    assert not any('editable control' in finding for finding in result['findings'])


def test_request_recipes_pass_existing_source_policy_and_exact_route_bindings():
    from app.custom_api import validate_bindings
    from app.custom_web import validate_piece
    source='\n'.join(item['source'] for item in request_recipes(api()))
    validate_piece('static/app.js',source)
    validate_bindings({'static/index.html':HTML,'static/app.js':source},api())


def test_trusted_recipe_executes_post_once_and_reports_failures_in_browser():
    from playwright.sync_api import sync_playwright
    recipe=request_recipes(api())[0]
    calls=[]
    with sync_playwright() as p:
        browser=p.chromium.launch(headless=True)
        page=browser.new_page()
        def respond(route):
            if route.request.url.endswith('/api/scale'):
                calls.append((route.request.method,route.request.post_data))
                route.fulfill(status=400,json={'error':'Quantity is invalid'})
            else:
                route.fulfill(content_type='text/html',body='<html lang="en"><title>Trusted recipe test</title></html>')
        page.route('http://127.0.0.1:8002/**',respond)
        page.goto('http://127.0.0.1:8002/')
        result=page.evaluate('async () => {'+recipe['source']+"; try {await requestRoute0({amount:3,factor:2}); return 'wrong';} catch(error) {return error.message;}}")
        assert result=='Quantity is invalid' and calls==[('POST','amount=3&factor=2')]
        browser.close()


def test_development_receives_handoff_only_for_frontend_without_extra_calls(service):
    project = create(service)
    received=[]
    def guard(stage,context):
        if stage=='custom_source':
            received.append(context)
    service.provider.guard=guard
    run,_=service.queue(project)
    service.execute(run)
    final=service.snapshot(project)
    assert final['state']=='completed',final['error']
    assert len(received)==4 and 'frontend_engineering' not in received[0]
    assert all('frontend_engineering' in context for context in received[1:])
    assert received[-1]['frontend_engineering']['controls']
    with zipfile.ZipFile(io.BytesIO(service.download(project))) as archive:
        report=json.loads(archive.read('FRONTEND_REVIEW.json'))
        assert report['run_id']==run and report['plan_version']==final['plan_version']
        assert report['browser_executed'] is False
        for path,digest in report['source_hashes'].items():
            assert sha256(archive.read(path)).hexdigest()==digest
