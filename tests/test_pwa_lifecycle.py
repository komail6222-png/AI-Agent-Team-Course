"""Metadata-only browser fixtures and ZIP consistency checks; no AI source or installed-device claims."""
from copy import deepcopy
from hashlib import sha256
import json
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright
import pytest

from app.pwa_delivery import build
from scripts.check_mobile_export import verified_files
from test_pwa_delivery import sources, zip_bytes


def rehash(files, change=None):
    report=json.loads(files['MOBILE_DELIVERY.json'])
    if change:
        change(report)
    report['adapted_sha256']={name:sha256(raw).hexdigest() for name,raw in files.items()
                              if name!='MOBILE_DELIVERY.json'}
    files['MOBILE_DELIVERY.json']=json.dumps(report).encode()


@pytest.mark.parametrize('damage',[
    'identity','external_start','adapter','original_source','unknown_asset','pretend_installation','missing_original',
])
def test_new_derivative_rejects_changed_runtime_identity_or_provenance_even_if_self_hashes_are_updated(damage):
    original,plan=sources()
    mobile=build(original,plan)
    if damage in {'identity','external_start'}:
        manifest=json.loads(mobile['static/mobile/manifest.webmanifest'])
        manifest.update({'id':'../../'} if damage=='identity' else {'start_url':'https://outside.invalid/'})
        mobile['static/mobile/manifest.webmanifest']=json.dumps(manifest).encode()
    elif damage=='adapter':
        mobile['mobile_wsgi.py']+=b'\n# Changed reviewed adapter\n'
    elif damage=='original_source':
        mobile['domain.py']+=b'\n# Changed original business source\n'
    elif damage=='unknown_asset':
        mobile['static/mobile/extra.txt']=b'unreviewed'
    elif damage=='pretend_installation':
        rehash(mobile,lambda report:report.update(device_installation_verified=True))
    else:
        rehash(mobile,lambda report:report.pop('original_source_sha256'))
    rehash(mobile)
    with pytest.raises(ValueError,match='Mobile v2'):
        verified_files(zip_bytes(mobile))


def test_legacy_v1_verification_returns_unchanged_bytes_without_silently_migrating_identity():
    original,plan=sources()
    legacy=build(original,plan)
    manifest=json.loads(legacy['static/mobile/manifest.webmanifest'])
    manifest['id']='../../'
    legacy['static/mobile/manifest.webmanifest']=json.dumps(manifest).encode()
    # Model a historical v1 bundle: verification must not retrofit v2 helper/test/metadata bytes.
    legacy['tests/test_mobile_delivery.py']=legacy['tests/test_mobile_delivery.py'].replace(
        b"    assert 'id' not in manifest  # Defaults to the processed start URL, preserving different subpath identities.\n",b'')
    rehash(legacy,lambda report:report.update(version='mobile-export-v1'))
    before=deepcopy(legacy)
    assert verified_files(zip_bytes(legacy))==before and legacy==before
    assert json.loads(legacy['static/mobile/manifest.webmanifest'])['id']=='../../'


def test_zip_case_aliases_are_rejected_before_hash_verification_or_extraction():
    original,plan=sources()
    mobile=build(original,plan)
    mobile['DOMAIN.py']=b'Unverified alias of domain.py on Windows'
    rehash(mobile)
    with pytest.raises(ValueError,match='case-insensitive'):
        verified_files(zip_bytes(mobile))


@pytest.mark.parametrize('legacy_id',[True,False])
def test_chromium_processed_manifest_proves_legacy_collision_and_new_subpath_identity(legacy_id):
    original,plan=sources()
    files=build(original,plan)
    manifest=json.loads(files['static/mobile/manifest.webmanifest'])
    if legacy_id:
        manifest['id']='../../'
    origin='https://metadata.test'
    roots=('/apps/alpha/','/apps/beta/')
    with sync_playwright() as p:
        browser=p.chromium.launch(headless=True)
        context=browser.new_context(viewport={'width':390,'height':844})
        unexpected=[]
        def respond(route):
            url=urlsplit(route.request.url)
            root=next((value for value in roots if url.path.startswith(value)),None)
            if url.scheme!='https' or url.netloc!='metadata.test' or root is None or route.request.method!='GET':
                unexpected.append(route.request.url)
                route.abort()
                return
            relative=url.path[len(root):]
            if relative=='static/mobile/manifest.webmanifest':
                route.fulfill(body=json.dumps(manifest),content_type='application/manifest+json')
            elif relative in files and relative.startswith('static/mobile/'):
                route.fulfill(body=files[relative],content_type='image/png')
            elif not relative:
                # Deliberately hand-authored metadata-only HTML: never execute a generated app or its JS here.
                route.fulfill(content_type='text/html',body='''<!doctype html><html lang="en"><head>
<meta name="viewport" content="width=device-width,initial-scale=1">
<link rel="manifest" href="static/mobile/manifest.webmanifest"></head>
<body>Reviewed metadata-only browser fixture</body></html>''',headers={
                    'Content-Security-Policy':"default-src 'none'; manifest-src 'self'; img-src 'self'; worker-src 'none'"})
            else:
                unexpected.append(route.request.url)
                route.abort()
        context.route('**/*',respond)
        identities=[]
        for root in roots:
            page=context.new_page()
            page.goto(origin+root)
            session=context.new_cdp_session(page)
            data=session.send('Page.getAppManifest')
            assert not data['errors'],data
            processed=data['manifest']
            assert processed['startUrl']==processed['scope']==origin+root
            assert processed['display']=='kStandalone'
            assert all(icon['url'].startswith(origin+root+'static/mobile/') for icon in processed['icons'])
            identities.append(processed['id'])
            # Reload/lifecycle metadata stability is distinct from actually installing a PWA on a phone.
            page.reload()
            assert session.send('Page.getAppManifest')['manifest']['id']==processed['id']
            page.close()
        expected=[origin+'/',origin+'/'] if legacy_id else [origin+root for root in roots]
        assert identities==expected
        assert not unexpected,unexpected
        context.close()
        browser.close()
