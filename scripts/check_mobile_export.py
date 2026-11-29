"""Verify a mobile ZIP's recorded bytes, then run its tests only in restricted Docker."""
import argparse
from hashlib import sha256
import io
import json
from pathlib import Path
from uuid import uuid4
import zipfile

from app.config import Settings
from app.sandbox import DockerSandbox
from app.pwa_delivery import safe_relative_path, validate_v2


def verified_files(raw):
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        entries=archive.infolist()
        if not 1<=len(entries)<=80 or sum(item.file_size for item in entries)>3_000_000:
            raise ValueError('Mobile archive exceeds extraction bounds')
        names=[item.filename for item in entries]
        if len(names)!=len(set(names)):
            raise ValueError('Mobile archive contains duplicate paths')
        if len(names)!=len({name.casefold() for name in names}):
            raise ValueError('Mobile archive contains paths that alias on case-insensitive filesystems')
        for item in entries:
            if not safe_relative_path(item.filename) or item.is_dir():
                raise ValueError('Mobile archive requires canonical relative file paths')
            if (item.external_attr>>16)&0o170000==0o120000:
                raise ValueError('Mobile archive symlinks are forbidden')
        files={name:archive.read(name) for name in names}
    report=json.loads(files['MOBILE_DELIVERY.json'])
    if not isinstance(report,dict) or report.get('version') not in {'mobile-export-v1','mobile-export-v2'} or report.get('entry_point')!='mobile_wsgi.application':
        raise ValueError('Unsupported mobile provenance')
    expected=report.get('adapted_sha256')
    if not isinstance(expected,dict) or set(expected)!=set(files)-{'MOBILE_DELIVERY.json'} or any(sha256(files[name]).hexdigest()!=digest for name,digest in expected.items()):
        raise ValueError('Mobile archive differs from its recorded source hashes')
    if report['version']=='mobile-export-v2':
        validate_v2(files,report)
    return files


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive',type=Path)
    args=parser.parse_args()
    if args.archive.stat().st_size>3_000_000:
        raise SystemExit('Mobile archive exceeds compressed size limit')
    files=verified_files(args.archive.read_bytes())
    if json.loads(files['MOBILE_DELIVERY.json'])['version']=='mobile-export-v1':
        print('Legacy mobile-export-v1 retained unchanged; subpath application identity may collide. '
              'An explicit new v2 adaptation and device/source review are required for migration.')
    root=Path(__file__).resolve().parents[1]
    target=(root/'.local'/'mobile-export-checks'/uuid4().hex).resolve()
    if root not in target.parents or target.exists():
        raise SystemExit('Unsafe or reused mobile check directory')
    for name,content in files.items():
        destination=target/name
        destination.parent.mkdir(parents=True,exist_ok=True)
        destination.write_bytes(content)
    result=DockerSandbox(Settings()).check(target)
    print(result.log)
    print('Mobile export check:',result.status,'— device installation remains separate acceptance.')
    raise SystemExit(0 if result.executed and result.status=='passed' else 1)


if __name__=='__main__':
    main()
