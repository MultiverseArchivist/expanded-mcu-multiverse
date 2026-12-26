"""Scoped historical migration regression; independent historical assets, no publication PASS.
No browser, publishing, or release profile alteration. Run in candidate with -B.
"""
import json
import tempfile
from pathlib import Path
import sys
import regression as r
from validate import sha, PROFILE, require
from security_fixtures import generate
def run(output):
    root=r.ROOT
    rel=root/'docs/releases'
    for name in (r.OLD_NAME,r.TARGET_NAME):
        require(sha((rel/name).read_bytes())==PROFILE['approved_workbooks'][name]['sha256'],'Historical workbook identity mismatch')
    before={p:sha(p.read_bytes()) for p in root.rglob('*') if p.is_file()}
    results=r.Results()
    with tempfile.TemporaryDirectory(prefix='mcu-historical-offline-') as d:
        tmp=Path(d); f=r.fixtures(root,tmp);f.update(generate(f['target'],f['old'],tmp))
        inputs={p:sha(p.read_bytes()) for p in f.values()}
        r.offline(root,tmp,f,results)
        results.run('historical_input_integrity',lambda:require(all(sha(p.read_bytes())==h for p,h in inputs.items()),'Fixture mutation'))
    results.run('repository_integrity',lambda:require({p:sha(p.read_bytes()) for p in root.rglob('*') if p.is_file()}==before,'Repository mutation'))
    data={'scope':'Historical v3.0.0 to v3.1.0 actual Python migration, synthetic progress, not publication or browser acceptance','tests':results.rows,'counts':{s:sum(t['status']==s for t in results.rows) for s in ('PASS','FAIL','BLOCKED')}}
    with output.open('x') as f:json.dump(data,f,indent=2)
    return int(any(x['status']!='PASS' for x in results.rows))
if __name__=='__main__':
    dest=Path(sys.argv[1]).resolve();require(not dest.is_relative_to(r.ROOT),'Evidence outside repo')
    sys.exit(run(dest))
