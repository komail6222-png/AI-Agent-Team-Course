"""Export compiler checks; any generated Python execution remains restricted Docker."""
from hashlib import sha256
import io
import json
import os
import struct
from urllib.parse import urljoin
import zlib
import zipfile

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.pwa_delivery import build, safe_relative_path
from app.sandbox import DockerSandbox
from app.main import create_app
from app.service import Conflict
from test_ratiolab_acceptance import generated
from app.custom_v2 import frontend
from test_custom_api import create
from test_custom_web import completed as completed_legacy
from scripts.check_mobile_export import verified_files


def sources():
    context,output,call=generated()
    output=frontend(call,context,output)
    return {file.path:file.content.encode('utf-8') for file in output.files},context['plan']


def png_size(raw):
    assert raw[:8]==b'\x89PNG\r\n\x1a\n'
    offset=8
    compressed=[]
    size=None
    while offset<len(raw):
        length=struct.unpack('>I',raw[offset:offset+4])[0]
        kind=raw[offset+4:offset+8]
        data=raw[offset+8:offset+8+length]
        crc=struct.unpack('>I',raw[offset+8+length:offset+12+length])[0]
        assert crc==zlib.crc32(kind+data)&0xffffffff
        if kind==b'IHDR':
            size=struct.unpack('>IIBBBBB',data)
        if kind==b'IDAT':
            compressed.append(data)
        offset+=length+12
    assert size and size[2:]==(8,6,0,0,0)
    assert len(zlib.decompress(b''.join(compressed)))==size[1]*(1+size[0]*4)
    return size[:2]


def test_explicit_mobile_copy_integrates_manifest_and_preserves_business_source():
    original,plan=sources()
    before=dict(original)
    mobile=build(original,plan)
    assert original==before
    for name,content in original.items():
        if name!='static/index.html':
            assert mobile[name]==content
    assert b'rel="manifest"' not in original['static/index.html']
    assert b'rel="manifest" href="static/mobile/manifest.webmanifest"' in mobile['static/index.html']
    report=json.loads(mobile['MOBILE_DELIVERY.json'])
    assert report['version']=='mobile-export-v2' and report['identity_policy']=='processed-start-url'
    assert not report['device_installation_verified'] and not report['offline_enabled']
    assert report['original_source_sha256']=={name:sha256(value).hexdigest() for name,value in original.items()}
    for name,digest in report['adapted_sha256'].items():
        assert sha256(mobile[name]).hexdigest()==digest


def test_manifest_and_png_icons_resolve_at_root_and_subpath_without_workers():
    files,plan=sources()
    plan['title']='<script>alert(1)</script>'
    mobile=build(files,plan)
    manifest=json.loads(mobile['static/mobile/manifest.webmanifest'])
    assert manifest['name']==plan['title']
    assert 'id' not in manifest
    assert plan['title'].encode() not in mobile['static/index.html']
    for root in ('https://example.invalid/','https://example.invalid/apps/ratio/'):
        location=urljoin(root,'static/mobile/manifest.webmanifest')
        assert urljoin(location,manifest['start_url'])==root
        assert urljoin(location,manifest['scope'])==root
        for icon in manifest['icons']:
            assert urljoin(location,icon['src']).startswith(root+'static/mobile/')
    for size in (192,512):
        assert png_size(mobile[f'static/mobile/icon-{size}.png'])==(size,size)
    assert png_size(mobile['static/mobile/apple-touch-icon.png'])==(180,180)
    assert not any('service-worker' in name for name in mobile)
    assert b'worker-src' not in mobile['mobile_wsgi.py']


@pytest.mark.parametrize('damage',['traversal','reserved','missing','existing_manifest'])
def test_export_refuses_ambiguous_or_incomplete_derivatives(damage):
    files,plan=sources()
    if damage=='traversal':
        files['../secret']=b'x'
    elif damage=='reserved':
        files['mobile_wsgi.py']=b'x'
    elif damage=='missing':
        del files['domain.py']
    else:
        files['static/index.html']=files['static/index.html'].replace(b'<head>',b'<head><link rel="manifest" href="elsewhere">')
    with pytest.raises(ValueError):
        build(files,plan)


def archive_files(data):
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return {name:archive.read(name) for name in archive.namelist()}


def zip_bytes(files):
    output=io.BytesIO()
    with zipfile.ZipFile(output,'w',zipfile.ZIP_DEFLATED) as archive:
        for name,content in files.items():
            archive.writestr(name,content)
    return output.getvalue()


def test_mobile_cli_verifies_all_bytes_before_any_docker_execution():
    files,plan=sources()
    mobile=build(files,plan)
    assert verified_files(zip_bytes(mobile))==mobile
    mobile['domain.py']+=b'\n# changed\n'
    with pytest.raises(ValueError,match='hashes'):
        verified_files(zip_bytes(mobile))
    mobile['../escape']=b'x'
    with pytest.raises(ValueError,match='relative'):
        verified_files(zip_bytes(mobile))


@pytest.mark.parametrize('path',['C:/escape.py','static/NUL.txt','static/file.py.','static/name ','../escape','/absolute','a\\b.py'])
def test_mobile_export_paths_cannot_escape_or_alias_windows_devices(path):
    assert not safe_relative_path(path)


def test_explicit_http_mobile_download_preserves_original_source_and_approval(service):
    project=create(service)
    run,_=service.queue(project)
    service.execute(run)
    before=service.snapshot(project)
    original=archive_files(service.download(project))
    with TestClient(create_app(service.settings,service)) as client:
        response=client.get(f'/api/projects/{project}/mobile-download')
        assert response.status_code==200,response.text
        assert response.headers['content-type']=='application/zip'
        assert 'attachment;' in response.headers['content-disposition']
        adapted=archive_files(response.content)
    assert adapted['app.py']==original['app.py']
    assert adapted['tests/test_app.py']==original['tests/test_app.py']
    assert b'rel="manifest"' in adapted['static/index.html']
    assert json.loads(adapted['MOBILE_DELIVERY.json'])['device_installation_verified'] is False
    assert archive_files(service.download(project))==original
    after=service.snapshot(project)
    for key in ('plan_digest','approved','files','state','browser_source_review'):
        assert after[key]==before[key]


def test_mobile_download_rejects_incomplete_custom_and_legacy_protocol(service):
    incomplete=create(service)
    with pytest.raises(Conflict,match='completed custom API'):
        service.download_mobile(incomplete)
    legacy,_=completed_legacy(service)
    with pytest.raises(Conflict,match='completed custom API'):
        service.download_mobile(legacy)


@pytest.mark.docker
def test_mobile_derivative_runs_original_acceptance_and_actual_wsgi_metadata_in_docker(tmp_path):
    if os.environ.get('RUN_DOCKER_TESTS')!='1':
        pytest.skip('Requires restricted Docker')
    files,plan=sources()
    mobile=build(files,plan)
    # pytest creates tmp_path as 0700; the sandbox runs as uid 65534, so mount a normal 0755 child directory.
    workspace=tmp_path/'mobile'
    for name,content in mobile.items():
        target=workspace/name
        target.parent.mkdir(parents=True,exist_ok=True)
        target.write_bytes(content)
    result=DockerSandbox(Settings()).check(workspace)
    assert result.executed and result.status=='passed',result.log
    assert '13 passed' in result.log
