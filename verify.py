"""Verify package bytes, recorded source/data hashes and sealed selections."""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent

def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))

def filehash(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()

def require(condition, message):
    if not condition:
        raise ValueError(message)

def verify_selection(folder):
    path = folder / 'ranking/selection.sealed.json'
    require(filehash(path) == read(folder / 'ranking/selection.seal.json')['sha256'], 'Selection seal mismatch')
    selection = read(path)
    require(filehash(folder / 'ranking/calibration.jsonl') == selection['calibration_sha256'], 'Calibration mismatch')
    require(read(ROOT / 'provenance/launch_provenance.json')['original_launch_sha256'] == selection['launch_sha256'], 'Launch mismatch')
    return selection['choices']

def verify_package():
    manifest = read(ROOT / 'MANIFEST.json')
    for name, entry in manifest['files'].items():
        path = ROOT / name
        require(path.is_file(), 'Missing file: ' + name)
        require(path.stat().st_size == entry['bytes'] and filehash(path) == entry['sha256'], 'Changed file: ' + name)
    launch = read(ROOT / 'provenance/launch_provenance.json')
    analysis = read(ROOT / 'provenance/analysis_provenance.json')
    for name, expected in launch['source_sha256'].items():
        path = ROOT / name
        if name in manifest['files']:
            require(filehash(path) == expected, 'Original source mismatch: ' + name)
    for name, expected in analysis['input_sha256'].items():
        if name.startswith(('data/ranking/', 'data/lifecycle/', 'data/hosting/')):
            require(filehash(ROOT / name) == expected, 'Original raw data mismatch: ' + name)
    choices = verify_selection(ROOT / 'data')
    counts = {}
    for family in ('ranking', 'lifecycle', 'hosting'):
        for path in sorted((ROOT / 'data' / family).glob('*.jsonl')):
            with path.open(encoding='utf-8') as stream:
                counts[family + '/' + path.stem] = sum(1 for line in stream if line.strip())
    require(counts == manifest['raw_record_counts'], 'Raw record inventory mismatch')
    print(json.dumps({'status': 'passed', 'files': len(manifest['files']), 'raw_records': counts,
                      'sealed_choices': len(choices), 'experiments_rerun': False}, indent=2), flush=True)
    return launch

if __name__ == '__main__':
    verify_package()
