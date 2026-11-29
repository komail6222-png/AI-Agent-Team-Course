"""Explicit exported-copy mobile adaptation, never a mutation of approved artifacts.

This compiler only transforms bytes. Generated Python is tested/executed in Docker.
It adds install metadata without workers, caching, network permissions or integrations.
"""
from hashlib import sha256
import json
from pathlib import PurePosixPath
import re
import struct
import zlib

VERSION = 'mobile-export-v2'
LINKS = '\n<link rel="manifest" href="static/mobile/manifest.webmanifest">\n<link rel="apple-touch-icon" href="static/mobile/apple-touch-icon.png">\n<meta name="theme-color" content="#164e63">\n'


def safe_relative_path(name):
    path=PurePosixPath(name)
    devices={'CON','PRN','AUX','NUL',*(f'COM{i}' for i in range(1,10)),*(f'LPT{i}' for i in range(1,10))}
    return bool(path.parts) and not path.is_absolute() and '..' not in path.parts and str(path)==name and not any(
        '\\' in part or ':' in part or part.endswith(('.', ' ')) or any(ord(c)<32 for c in part)
        or part.split('.')[0].upper() in devices for part in path.parts)


def icon_png(size):
    """Original geometric icon, encoded with the standard library; no external asset."""
    def chunk(kind, data):
        return struct.pack('>I',len(data))+kind+data+struct.pack('>I',zlib.crc32(kind+data)&0xffffffff)
    rows=[]
    for y in range(size):
        row=bytearray(b'\0')
        for x in range(size):
            tile=any(a*size//8<=x<b*size//8 and c*size//8<=y<d*size//8
                     for a,b,c,d in ((2,3,2,3),(4,6,2,3),(2,3,4,6),(4,6,4,6)))
            row.extend((255,255,255,255) if tile else (22,78,99,255))
        rows.append(bytes(row))
    return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',size,size,8,6,0,0,0))+chunk(b'IDAT',zlib.compress(b''.join(rows)))+chunk(b'IEND',b'')


WSGI = '''"""Project-authored metadata adapter. Execute only inside the approved Docker sandbox."""
from pathlib import Path
from app import application as backend

ASSETS = {
    '/static/mobile/manifest.webmanifest': 'application/manifest+json',
    '/static/mobile/icon-192.png': 'image/png',
    '/static/mobile/icon-512.png': 'image/png',
    '/static/mobile/apple-touch-icon.png': 'image/png',
}

def application(environ, start_response):
    path = environ.get('PATH_INFO', '/')
    if path not in ASSETS:
        return backend(environ, start_response)
    if environ.get('REQUEST_METHOD', 'GET') not in {'GET', 'HEAD'}:
        start_response('405 Method Not Allowed', [('Allow','GET, HEAD'),('Content-Length','0')])
        return [b'']
    data = (Path(__file__).parent / path.lstrip('/')).read_bytes()
    start_response('200 OK', [('Content-Type',ASSETS[path]),('Content-Length',str(len(data))),
        ('X-Content-Type-Options','nosniff'),('Cache-Control','no-store')])
    return [b'' if environ.get('REQUEST_METHOD') == 'HEAD' else data]
'''

DOCKER_TESTS = '''"""Project-authored mobile metadata checks; device installation is separate evidence."""
import io
import json
from mobile_wsgi import application

def request(path, method='GET'):
    response = {}
    def start_response(status, headers):
        response.update(status=status, headers=dict(headers))
    body = b''.join(application({'REQUEST_METHOD':method, 'PATH_INFO':path, 'QUERY_STRING':'',
        'CONTENT_LENGTH':'0', 'wsgi.input':io.BytesIO()}, start_response))
    return response, body

def test_manifest_and_icons_resolve_through_actual_wsgi():
    response, raw = request('/static/mobile/manifest.webmanifest')
    assert response['status'] == '200 OK'
    assert response['headers']['Content-Type'] == 'application/manifest+json'
    manifest = json.loads(raw)
    assert manifest['start_url'] == manifest['scope'] == '../../'
    assert 'id' not in manifest  # Defaults to the processed start URL, preserving different subpath identities.
    assert manifest['display'] == 'standalone'
    for icon in manifest['icons']:
        response, image = request('/static/mobile/'+icon['src'])
        assert response['status'] == '200 OK' and image.startswith(b'\\x89PNG\\r\\n\\x1a\\n')
        assert response['headers']['X-Content-Type-Options'] == 'nosniff'

def test_root_has_integrated_manifest_without_worker_permissions():
    response, raw = request('/')
    assert response['status'].startswith('200')
    assert b'rel="manifest" href="static/mobile/manifest.webmanifest"' in raw
    assert b'apple-touch-icon' in raw
    assert b'serviceWorker' not in raw

def test_mobile_assets_are_read_only_and_support_head():
    response, raw = request('/static/mobile/icon-192.png', 'HEAD')
    assert response['status'] == '200 OK' and raw == b''
    response, raw = request('/static/mobile/icon-192.png', 'POST')
    assert response['status'].startswith('405') and raw == b''
'''

GUIDE = '''# Mobile export adaptation — engineering review required

This is an explicit derivative of the approved source, not the original accepted artifact.
`MOBILE_DELIVERY.json` records the original hashes and the adapted files. Original app.py,
domain.py and independent acceptance tests remain unchanged; static/index.html is explicitly adapted.
Use `mobile_wsgi.application` as the WSGI entry point inside the restricted Docker runtime.
Run the original tests and tests/test_mobile_delivery.py in Docker before fresh source review.
Never execute generated app.py/domain.py on the host. Metadata checks are not business acceptance.

The root HTML links a local manifest, 192/512 PNG icons and a 180px Apple touch icon. The manifest
uses paths relative to its own location, so start_url/scope resolve to the application root even
under a subpath. Version 2 omits the optional id: the browser uses the processed start_url as identity,
so separate application paths do not collide at origin root. Changing an already installed v1 identity
requires an explicit migration/reinstallation decision; existing exports are never rewritten.
The adapter serves these exact four assets with fixed MIME types; writes are refused.
Normal application requests delegate to the original WSGI application. There is no service worker,
offline data, background sync, dependency download or payment/account integration.

Review the app name/placeholder icons, then test the derivative's mobile UI, original business behavior,
installation and standalone lifecycle on the intended Android/iOS devices. HTTPS is required for
public device access; loopback development behavior is not public hosting. Installation UI/eligibility
depends on the browser/platform. Device installation has not been certified by this export.
Do not relax the workspace preview CSP or expose its unauthenticated controller. Existing previews
still use the original approved artifact and do not automatically use this mobile adaptation.
'''


def build(files, plan):
    """Return an explicitly adapted copy; never edit the caller's files or execute them."""
    if not 1 <= len(files) <= 60 or sum(len(value) for value in files.values())>2_000_000:
        raise ValueError('Mobile export exceeds source bounds')
    for name,value in files.items():
        if not isinstance(value,bytes) or not safe_relative_path(name):
            raise ValueError('Mobile export requires canonical relative byte files')
        if name in {'mobile_wsgi.py','MOBILE_DELIVERY.json','MOBILE_README.md','tests/test_mobile_delivery.py'} or name.startswith('static/mobile/'):
            raise ValueError('Mobile adaptation already exists or uses reserved paths')
    if not {'app.py','domain.py','static/index.html','tests/test_app.py'} <= files.keys():
        raise ValueError('Mobile export requires a complete custom web application')
    title=plan.get('title')
    if not isinstance(title,str) or not 1<=len(title)<=200:
        raise ValueError('Mobile export requires a bounded application title')
    html=files['static/index.html'].decode('utf-8')
    if len(re.findall(r'<head(?:\s[^>]*)?>',html,re.I))!=1 or re.search(r'rel\s*=\s*[\"\']?manifest\b',html,re.I):
        raise ValueError('Mobile export requires one head and no existing manifest linkage')
    adapted=dict(files)
    adapted['static/index.html']=re.sub(r'(<head(?:\s[^>]*)?>)',lambda match:match.group(0)+LINKS,html,count=1,flags=re.I).encode('utf-8')
    # Unlike start_url/scope, id is resolved against the origin, not this nested manifest URL.
    # Its defined default is the processed start URL; omitting it supports arbitrary approved hosting subpaths.
    manifest={'name':title,'short_name':title[:24],'start_url':'../../','scope':'../../',
        'display':'standalone','background_color':'#ffffff','theme_color':'#164e63',
        'icons':[{'src':f'icon-{size}.png','sizes':f'{size}x{size}','type':'image/png','purpose':'any'} for size in (192,512)]}
    adapted['static/mobile/manifest.webmanifest']=json.dumps(manifest,ensure_ascii=False,indent=2).encode('utf-8')
    for size in (192,512):
        adapted[f'static/mobile/icon-{size}.png']=icon_png(size)
    adapted['static/mobile/apple-touch-icon.png']=icon_png(180)
    adapted['mobile_wsgi.py']=WSGI.encode('utf-8')
    adapted['tests/test_mobile_delivery.py']=DOCKER_TESTS.encode('utf-8')
    adapted['MOBILE_README.md']=GUIDE.encode('utf-8')
    evidence={'version':VERSION,'classification':'explicit engineering adaptation; fresh acceptance/source review required',
        'identity_policy':'processed-start-url',
        'device_installation_verified':False,'offline_enabled':False,'entry_point':'mobile_wsgi.application',
        'original_source_sha256':{name:sha256(value).hexdigest() for name,value in sorted(files.items())},
        'adapted_sha256':{name:sha256(value).hexdigest() for name,value in sorted(adapted.items())},
        'adapted_hash_excludes':'MOBILE_DELIVERY.json (this provenance file)'}
    adapted['MOBILE_DELIVERY.json']=json.dumps(evidence,indent=2).encode('utf-8')
    return adapted


def validate_v2(files, report):
    """Check a new derivative against trusted compiler bytes and its claimed original hashes.

    This is consistency verification, not cryptographic authorship or personal source approval.
    Legacy v1 ZIPs use their old verifier and are never rewritten to satisfy v2.
    """
    if (report.get('version')!=VERSION or report.get('identity_policy')!='processed-start-url'
            or report.get('device_installation_verified') is not False or report.get('offline_enabled') is not False):
        raise ValueError('Mobile v2 provenance must retain its unverified device and identity policy')
    originals=report.get('original_source_sha256')
    if not isinstance(originals,dict) or not {'app.py','domain.py','static/index.html','tests/test_app.py'}<=originals.keys():
        raise ValueError('Mobile v2 original source provenance is incomplete')
    additions={'mobile_wsgi.py','MOBILE_README.md','tests/test_mobile_delivery.py',
               'static/mobile/manifest.webmanifest','static/mobile/icon-192.png',
               'static/mobile/icon-512.png','static/mobile/apple-touch-icon.png'}
    if set(files)!=set(originals)|additions|{'MOBILE_DELIVERY.json'} or set(originals)&(additions|{'MOBILE_DELIVERY.json'}):
        raise ValueError('Mobile v2 contains missing or unrecorded adaptation files')
    trusted={'mobile_wsgi.py':WSGI.encode('utf-8'),'tests/test_mobile_delivery.py':DOCKER_TESTS.encode('utf-8'),
             'MOBILE_README.md':GUIDE.encode('utf-8'),
             **{f'static/mobile/icon-{size}.png':icon_png(size) for size in (192,512)},
             'static/mobile/apple-touch-icon.png':icon_png(180)}
    if any(files[name]!=content for name,content in trusted.items()):
        raise ValueError('Mobile v2 trusted metadata adapter or assets changed')
    html=files['static/index.html'].decode('utf-8')
    if html.count(LINKS)!=1:
        raise ValueError('Mobile v2 manifest links differ from the reviewed integration')
    for name,digest in originals.items():
        original=html.replace(LINKS,'',1).encode('utf-8') if name=='static/index.html' else files[name]
        if sha256(original).hexdigest()!=digest:
            raise ValueError('Mobile v2 differs from its claimed original business source')
    manifest=json.loads(files['static/mobile/manifest.webmanifest'])
    if not isinstance(manifest,dict):
        raise ValueError('Mobile v2 manifest must be a JSON object')
    title=manifest.get('name')
    if not isinstance(title,str) or not 1<=len(title)<=200:
        raise ValueError('Mobile v2 manifest name is invalid')
    expected={'name':title,'short_name':title[:24],'start_url':'../../','scope':'../../',
        'display':'standalone','background_color':'#ffffff','theme_color':'#164e63',
        'icons':[{'src':f'icon-{size}.png','sizes':f'{size}x{size}','type':'image/png','purpose':'any'} for size in (192,512)]}
    if manifest!=expected:
        raise ValueError('Mobile v2 manifest differs from reviewed local metadata or identity policy')
