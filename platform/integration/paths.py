"""Private, explicit run directories and immutable export identities."""
from __future__ import annotations
import os
import re
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
P1 = ROOT / 'Phase1'
P2 = ROOT / 'Phase2'
if str(P2/'src') not in sys.path:
    sys.path.insert(0, str(P2/'src'))
from phase2.common import require, file_sha, write_new, read_json


def create_job(base: Path) -> Path:
    base.mkdir(mode=0o700, parents=True, exist_ok=True)
    job = base / uuid.uuid4().hex
    job.mkdir(mode=0o700)
    return job.resolve()


def verify_job(job: Path) -> dict:
    job = job.resolve(strict=True)
    m = read_json(job/'analysis_manifest.json')
    require(m.get('version') == '1.0', 'unknown analysis manifest')
    require(file_sha(job/'phase1_export.json') == m['report_sha256'], 'Phase 1 export changed')
    from phase2.common import confined
    source_root = job/'sources'
    expected = m['files']
    require(isinstance(expected, dict), 'invalid source manifest')
    for rel, h in expected.items():
        require(file_sha(confined(source_root, rel)) == h, 'staged source changed: '+rel)
    actual = {p.relative_to(source_root).as_posix() for p in source_root.rglob('*') if p.is_file()}
    require(actual == set(expected), 'source snapshot file set changed')
    return m


def save_new_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    with path.open('xb') as f:
        f.write(data); f.flush(); os.fsync(f.fileno())


def selection_dir(job: Path, mode: str, threshold: int|None, upper_threshold: int|None=None) -> Path:
    require(mode in {'all','gt','ge','range'}, 'bad selection mode')
    require((mode=='all' and threshold is None) or (mode!='all' and type(threshold) is int and threshold>=1), 'bad threshold')
    require((mode=='range' and type(upper_threshold) is int and upper_threshold>=threshold) or (mode!='range' and upper_threshold is None), 'bad upper threshold')
    return job/'generations'/('all' if mode=='all' else f'range_{threshold}_{upper_threshold}' if mode=='range' else f'{mode}_{threshold}')
