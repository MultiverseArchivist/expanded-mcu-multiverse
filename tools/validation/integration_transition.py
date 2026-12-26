#!/usr/bin/env python3
"""Shared GH-008/BL-016 existing-schema migration-transition regression.
Uses only approved public release assets and generated synthetic progress, or the
verified historical acceptance kit. Does not define any CE v3.2.0 schema fields.
"""
import argparse, copy, json, subprocess, sys, tempfile
from pathlib import Path

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root',type=Path,default=Path(__file__).resolve().parents[2])
    p.add_argument('--kit',type=Path,help='Optional extracted, verified historical acceptance kit')
    p.add_argument('--case',choices=['cross_classification','project_without_progress_fields'],action='append')
    p.add_argument('--results',type=Path,required=True)
    a=p.parse_args(); root=a.root.resolve(); output=a.results.resolve()
    if output.is_relative_to(root):p.error('Write QA results outside the candidate repository')
    sys.path.insert(0,str(root/'tools/validation'))
    import regression as r
    import validate as v
    import legacy_fixture
    cases=a.case or ['cross_classification','project_without_progress_fields']
    summary={'fixture_version':'existing-public-schema-transition-v1','scope':'Synthetic ID placement changes only; no real classification change or CE-1 eligibility rule is asserted.','tests':[]}
    original=copy.deepcopy(r.EXPECTED)
    try:
        source=legacy_fixture.snapshot(root)
        with tempfile.TemporaryDirectory(prefix='mcu-transition-') as d:
            # The actual gate must accept a disposable v3.1.0 fixture before any case runs.
            # The fixture carries the current migration engine and authenticated public workbooks.
            d=Path(d); root=legacy_fixture.build(d/'repo',a.root.resolve()); legacy_fixture.require_clean(root)
            summary['precondition']='Clean historical fixture accepted by the actual development gate and rejected for publication'
            f=r.fixtures(root,d,a.kit.resolve() if a.kit else None)
            for case in cases:
                record={'test':case,'status':'FAIL'}; summary['tests'].append(record)
                try:
                    # Swap IDs in a disposable target to simulate placement changes.
                    # Target metadata remains authoritative for the fixture only.
                    ids=('MCU-000001','OPT-000002' if case=='cross_classification' else 'FUT-000001')
                    target=d/(case+'-target.xlsx')
                    r.rewrite(f['target'],target,{ids[0]:{'id':ids[1]},ids[1]:{'id':ids[0]}})
                    before={q:v.sha(q.read_bytes()) for q in (f['old'],f['baseline'],f['target'],target)}
                    dest=d/(case+'-output.xlsx'); report=d/(case+'-report.json')
                    proc=subprocess.run([sys.executable,str(root/'tools/validation/test_only_target.py'),str(f['old']),str(target),'--old-baseline',str(f['baseline']),'--output',str(dest),'--report',str(report)],capture_output=True,text=True,timeout=180)
                    record['exit']=proc.returncode
                    v.require(proc.returncode==0 and dest.is_file() and report.is_file(),'Migration failed: '+proc.stderr[-500:])
                    data=json.loads(report.read_text()); record['moves']=data['moved'];record['copied_fields']=data['copied_fields'];record['migration_result']=data['result']
                    v.require({m['id'] for m in data['moved']}==set(ids),'Incorrect reported ID transitions')
                    r.EXPECTED=copy.deepcopy(original);r.EXPECTED['moved']=2
                    if case=='project_without_progress_fields':
                        # This is the known legacy Future Releases sheet, NOT the
                        # forthcoming reporting-eligibility/nonactionable schema.
                        for field in ('status','rating','completed_on'):r.EXPECTED['copied_fields'][field]-=1
                        r.EXPECTED['ids'].pop(ids[0]);
                        review=[x for x in data['review'] if x.get('id')==ids[0] and x.get('field') in ('status','rating','completed_on')]
                        v.require({x['field'] for x in review}=={'status','rating','completed_on'},'Missing historical progress review values')
                        v.require(all('no matching dedicated personal field' in x['reason'] for x in review),'Unexpected historical-progress explanation')
                        by_field={x['field']:x['old_value'] for x in review}
                        want=original['ids'][ids[0]]
                        v.require(by_field['status']==want['status'] and float(by_field['rating'])==want['rating'] and r.date(by_field['completed_on'])==want['completed_on'],'Historical report values differ')
                        record['historical_progress_review']=review
                        record['limitation']='Historical progress is retained in the migration report, not transferred into the target workbook because the legacy project sheet has no dedicated fields. CE v3.2.0 in-workbook preservation remains unverified.'
                    record['normalized_progress_digest']=r.verify_output(dest.read_bytes(),target,data,True)
                    record['inputs_unchanged']=all(v.sha(q.read_bytes())==h for q,h in before.items());v.require(record['inputs_unchanged'],'Input modified')
                    record['status']='PASS'
                except Exception as e:record['error']=str(e)[:1000]
                finally:r.EXPECTED=copy.deepcopy(original)
                # Persist completed results after every case, so a timeout cannot
                # obscure previously completed tests.
                print(json.dumps(record,indent=2),flush=True);output.write_text(json.dumps(summary,indent=2)+'\n')
        v.require(legacy_fixture.snapshot(a.root.resolve())==source,'Repository changed during test')
    except Exception as e:summary['tests'].append({'test':'setup','status':'FAIL','error':str(e)[:1000]})
    summary['counts']={s:sum(t['status']==s for t in summary['tests']) for s in ('PASS','FAIL')};output.write_text(json.dumps(summary,indent=2)+'\n')
    return int(bool(summary['counts']['FAIL']))
if __name__=='__main__':sys.exit(main())
