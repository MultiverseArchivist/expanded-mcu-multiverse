#!/usr/bin/env python3
"""Public CE-2C checkpoint and exact v3.3.0 integration tests; synthetic progress only.
The CE-2C target is an external development input, never a published asset. The v3.3.0
target is the exact official workbook in docs/releases, upgraded with the files of the release ZIP. Each target has its own pins.
"""
import argparse, hashlib, json, shutil, subprocess, sys, tempfile, zipfile
from contextlib import ExitStack
from pathlib import Path
from collections import Counter
import xml.etree.ElementTree as ET
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'docs/offline'))
import migrate_progress as m
N='{'+m.NS+'}'
# Per-target pins. The CE-2C row keeps the original historical expectations unchanged.
TARGETS={
 'ab3604ea680c403d0b4f06326abaf3bba33d0a54cfd46c3066f748acc9f8d1a9':{'name':'CE-2C','moves':{'3.1.0':{'MCU-000728','FUT-000021'}}},
 'd2ba6e5d111898d16086b595e32c8160e24a337f172048209dcbee2be379b11d':{'name':'v3.3.0','moves':{
  '3.0.0':{'FUT-000001','FUT-000002'},
  '3.1.0':{'MCU-000728','FUT-000021','FUT-000001','FUT-000002','FUT-000022'},'3.2.0':set(),'same':set()}},
}
HIST=['OPT-000037','DOC-000001','DOC-000025','DOC-000031','DOC-000037','DOC-000038','DOC-000083','DOC-000084']
CASES=['v300','v310','v320','untouched','ce2c','invalid_role','blank_role','unexpected_component','external_relationship']
def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def req(b,msg):
    if not b: raise AssertionError(msg)
def archive_edit(src,dst,repl):
    with zipfile.ZipFile(src) as z, zipfile.ZipFile(dst,'w',zipfile.ZIP_DEFLATED) as o:
        for i in z.infolist(): o.writestr(i,repl.get(i.filename,z.read(i.filename)))
def synthetic(src,dst,progress):
    with m.Workbook(src) as w:
        changed=set()
        for pid,fields in progress.items():
            e=w.index[pid]; changed.add(e.sheet)
            for key,v in fields.items(): m.put(e,key,m.Value('number' if key=='rating' else 'text',str(v)))
        archive_edit(src,dst,{w.paths[s]:w.docs[s].toxml(encoding='UTF-8') for s in changed})
def invalid_role(src,dst,pid,value):
    with m.Workbook(src) as w:
        e=w.index[pid]; e.columns['fixture_role']='AL'; m.put(e,'fixture_role',m.Value('text',value));archive_edit(src,dst,{w.paths[e.sheet]:w.docs[e.sheet].toxml(encoding='UTF-8')})
def structural_verify(target,out,expected):
    with m.Workbook(target) as base,m.Workbook(out) as w:
        req(set(base.index)==set(w.index),'ID set changed'); req(base.paths==w.paths,'worksheet paths changed')
        req(not w.duplicates and not w.missing,'invalid ID output')
        for pid,e in base.index.items():
            a=w.index[pid]; req(e.sheet==a.sheet and e.asset_role==a.asset_role and e.row.getAttribute('r')==a.row.getAttribute('r'),'identity/role changed '+pid)
            for k in ('status','completed_on','rating'):
                if k not in e.columns:continue
                v=a.values[k].data; want=str(expected.get(pid,{}).get(k,e.values[k].data))
                # Legacy explicit Not Started is transferred into blank historical status.
                req((float(v)==float(want) if k=='rating' and v and want else v==want),'progress mismatch '+pid+' '+k+' '+v+' != '+want)
        positions={}
        for s in m.SHEETS:
            rows=[(int(e.row.getAttribute('r')),e) for e in w.index.values() if e.sheet==s and m.normal(e.asset_role) not in m.HISTORICAL_ROLES]
            incomplete=[r for r,e in rows if m.normal(e.values['status'].data)!='completed']; wanted=min(incomplete or [r for r,e in rows] or [2]);view=m.child(m.child(w.docs[s].documentElement,'sheetViews'),'sheetView');pane=m.child(view,'pane'); actual=pane.getAttribute('topLeftCell') if pane is not None else view.getAttribute('topLeftCell');req(actual==('C' if pane is not None else 'A')+str(wanted),'navigation mismatch '+s+' '+actual);positions[s]=actual
        # Compare complete sheet trees, excluding only permitted personal-cell payload,
        # formula caches and documented view attributes. Style indices remain checked.
        changed_cells={base.paths[e.sheet]:set() for e in base.index.values() if e.sheet in m.SHEETS}
        for pid,fields in expected.items():
            e=base.index[pid]
            for k in fields: changed_cells[base.paths[e.sheet]].add(e.columns[k]+e.row.getAttribute('r'))
        count=0; caches=0
        with zipfile.ZipFile(target) as z,zipfile.ZipFile(out) as o:
            req(set(z.namelist())==set(o.namelist()),'package members changed');req(o.testzip() is None,'CRC')
            for path in z.namelist():
                if path not in base.paths.values() and path!='xl/workbook.xml':req(z.read(path)==o.read(path),'package part changed '+path);continue
                x=ET.fromstring(z.read(path)); y=ET.fromstring(o.read(path))
                if path=='xl/workbook.xml':
                    cp=y.find(N+'calcPr');req(cp is not None and all(cp.get(k)==v for k,v in {'calcMode':'auto','fullCalcOnLoad':'1','forceFullCalc':None}.items()),'calculation flags')
                    for t in (x,y):
                        c=t.find(N+'calcPr')
                        if c is not None:
                            for k in ('calcMode','fullCalcOnLoad','forceFullCalc'):c.attrib.pop(k,None)
                    req(ET.tostring(x)==ET.tostring(y),'workbook metadata changed');continue
                for a,b in ((x,False),(y,True)):
                    for c in a.iter(N+'c'):
                        if c.find(N+'f') is not None:
                            if b: count+=1; caches+=sum(bool(v.text) for v in c.findall(N+'v'))
                            for v in c.findall(N+'v'):c.remove(v)
                        if c.get('r') in changed_cells.get(path,set()):
                            req(c.find(N+'f') is None,'personal formula changed');c.attrib.pop('t',None)
                            for v in list(c):c.remove(v)
                    if path in changed_cells:
                        view=a.find(N+'sheetViews')
                        if view is not None:
                            for q in view.iter():
                                for k in ('topLeftCell','activeCell','sqref','activeCellId'):q.attrib.pop(k,None)
                req(ET.tostring(x)==ET.tostring(y),'nonprogress sheet structure changed '+path)
            req(caches==0,'stale formula cache')
        return {'ids':len(w.index),'formula_nodes':count,'populated_formula_caches':caches,'navigation':positions,'all_nonprogress_sheet_cells_and_metadata_equal':True,'package_parts_equal':True}
def browser_session(stack, engine, executable, target):
    from browser_guard import preflight, launch_options, verify_launched_browser
    preflight(ROOT, executable, external_target=target)
    from playwright.sync_api import sync_playwright
    from regression import server
    url=stack.enter_context(server(ROOT/'docs'))
    p=stack.enter_context(sync_playwright())
    b=getattr(p,engine).launch(**launch_options(engine,executable));stack.callback(b.close)
    verify_launched_browser(b,engine)
    ctx=b.new_context(accept_downloads=True,locale='en-US',service_workers='block')
    requests=[];errors=[]
    def route(rt):
        r=rt.request
        if not r.url.startswith(url) or r.method not in ('GET','HEAD') or r.post_data is not None:
            requests.append((r.method,r.url));rt.abort()
        else:rt.continue_()
    ctx.route('**/*',route);page=ctx.new_page();page.on('pageerror',lambda e:errors.append(str(e)))
    page.goto(url+'update.html',timeout=30000)
    return page,url,requests,errors

def browser_case(session,src,target,baseline,out,rp):
    page,url,_,_=session;page.goto(url+'update.html',timeout=30000)
    page.locator('#old').set_input_files(src);page.locator('input[value=local]').check();page.locator('#local').set_input_files(target)
    if baseline:page.locator('#baseline').set_input_files(baseline)
    page.locator('#run').click();page.locator('#results').wait_for(timeout=120000)
    with page.expect_download() as d:page.locator('#report-link').click()
    shutil.copyfile(d.value.path(),rp)
    if page.locator('#file-link').is_visible():
        with page.expect_download() as d:page.locator('#file-link').click()
        shutil.copyfile(d.value.path(),out)
        return 0
    return 2

def browser_refusal(session,src,target):
    page,url,_,_=session;page.goto(url+'update.html',timeout=30000)
    page.locator('#old').set_input_files(src);page.locator('input[value=local]').check();page.locator('#local').set_input_files(target);page.locator('#run').click()
    page.wait_for_function("document.querySelector('#activity').textContent.includes('is not the official blank Community Edition')",timeout=30000)
    req(not page.locator('#results').is_visible(),'Unofficial target produced a result')

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--target',required=True,type=Path);ap.add_argument('--results',required=True,type=Path);ap.add_argument('--case',choices=CASES,action='append');ap.add_argument('--browser',choices=['chromium','firefox']);ap.add_argument('--executable');ap.add_argument('--compare-python',type=Path);a=ap.parse_args();target=a.target.resolve();req(sha(target) in TARGETS,'Target SHA is not a pinned regression target');pins=TARGETS[sha(target)];req(not a.results.resolve().is_relative_to(ROOT),'report outside repository')
    result={'target_sha256':sha(target),'target_name':pins['name'],'engine':a.browser or 'python','tests':[]}; rel=ROOT/'docs/releases';historical={pid:{'status':'On Hold' if pid=='DOC-000001' else 'Completed','completed_on':'2026-11-01','rating':7.25+i/4} for i,pid in enumerate(HIST)}
    cases=a.case or CASES
    with ExitStack() as stack:
        d=Path(stack.enter_context(tempfile.TemporaryDirectory(prefix='ce2c-regression-')))
        session=None
        if a.browser:
            try:session=browser_session(stack,a.browser,a.executable,target)
            except Exception as e:
                message=str(e);blocked=any(x in message for x in ('SEC-01D BLOCKED','ERR_BLOCKED_BY_ADMINISTRATOR',"Executable doesn't exist",'Host system is missing dependencies','Failed to launch','No module named'))
                status='BLOCKED' if blocked else 'FAIL';result['tests']=[{'case':'browser_startup','status':status,'error':message[:1200]}];result['counts']={status:1};a.results.write_text(json.dumps(result,indent=2)+'\n');print(message);return 1
        with zipfile.ZipFile(rel/json.loads((rel/'latest.json').read_text())['distribution']['file']) as z:z.extractall(d/'kit')
        for case in cases:
            rec={'case':case,'status':'FAIL'};result['tests'].append(rec)
            try:
                old=next(rel.glob('*_v3.%s.0_*.xlsx'%case[2])) if case in ('v300','v320') else next(rel.glob('*_v3.1.0_*.xlsx')) if case!='ce2c' else target
                progress={**historical,'MCU-000001':{'status':'Completed','completed_on':'2026-11-02','rating':8.5},'OPT-000001':{'status':'In Progress'}}
                if case=='v310':progress['MCU-000728']={'status':'Completed','completed_on':'2026-11-03','rating':6.75}
                if case=='untouched':progress={'MCU-000001':progress['MCU-000001']}  # The eight historical rows keep their default Not Started.
                if case=='ce2c':progress['OPT-000037']={'status':'Not Started','completed_on':'2026-11-01','rating':7.25}
                src=d/(case+'-source.xlsx');synthetic(old,src,progress); new=target
                if case in ('invalid_role','blank_role'):
                    new=d/(case+'-target.xlsx');invalid_role(target,new,'DOC-000001','bogus role' if case=='invalid_role' else '')
                if case=='unexpected_component':
                    new=d/(case+'-target.xlsx');new.write_bytes(target.read_bytes())
                    with zipfile.ZipFile(new,'a') as z:z.writestr('xl/unexpected.xml','<synthetic/>')
                if case=='external_relationship':
                    new=d/(case+'-target.xlsx');path='xl/_rels/workbook.xml.rels'
                    with zipfile.ZipFile(target) as z:r=ET.fromstring(z.read(path))
                    ET.SubElement(r,'{'+m.PACKAGE_REL+'}Relationship',{'Id':'rIdSynthetic','Type':m.REL_PREFIX+'externalLink','Target':'https://example.invalid/','TargetMode':'External'})
                    archive_edit(target,new,{path:ET.tostring(r,encoding='utf-8',xml_declaration=True)})
                out=d/(case+'-out.xlsx');rp=d/(case+'-report.json'); before={str(p):sha(p) for p in (old,src,target,new)}
                cmd=[sys.executable,'-B',str(d/'kit/migrate_progress.py'),str(src),str(new),'--output',str(out),'--report',str(rp)]
                if case=='v300':cmd+=['--old-baseline',str(old)]
                if sha(new)!=m.OFFICIAL_TARGET_SHA256:
                    if session:
                        # The page refuses any other workbook before reading it. Deeper rejection reasons are covered offline.
                        browser_refusal(session,src,new);rec.update(result='refused: not the official workbook',output_exists=False,inputs_unchanged=all(sha(Path(q))==h for q,h in before.items()));req(rec['inputs_unchanged'],'input changed');rec['status']='PASS';continue
                    cmd[2]=str(ROOT/'tools/validation/test_only_target.py')
                if session:code=browser_case(session,src,new,old if case=='v300' else None,out,rp)
                else:
                    p=subprocess.run(cmd,capture_output=True,text=True,timeout=180);req(rp.exists(),'No report: '+p.stderr[-500:]);code=p.returncode
                r=json.loads(rp.read_text());rec.update(exit=code if not session else None,result=r['result'],error=r.get('error'),output_exists=out.exists());req(all(sha(Path(q))==h for q,h in before.items()),'input changed');rec['inputs_unchanged']=True
                if case in ('invalid_role','blank_role','unexpected_component','external_relationship'):
                    req(code==2 and not out.exists(),'expected rejection');req(('asset role' if case.endswith('role') else 'member' if case=='unexpected_component' else 'external workbook relationship') in (r.get('error') or '').lower(),'unexpected rejection reason');rec['status']='PASS'
                else:
                    req(code==0 and out.exists(),'migration unsuccessful');rec.update(structural_verify(target,out,progress));req({e['id'] for e in r['historical_progress']}==set(HIST)&set(progress),'history report IDs');req(all(set(e['copied_fields'])=={'status','rating','completed_on'} for e in r['historical_progress']),'history fields missing');rec['historical_ids']=[i for i in HIST if i in progress];rec['copied_fields']=r['copied_fields'];rec['moves']=r['moved'];rec['new_entries']=len(r['new_entries']);rec['removed_entries']=len(r['removed']);req(not r['removed'],'lost permanent ID')
                    moves=pins['moves'].get({'v300':'3.0.0','v310':'3.1.0','v320':'3.2.0','untouched':'3.1.0'}.get(case,'same'))
                    if moves is not None:req({x['id'] for x in r['moved']}==moves,'transition discrepancy')
                    rec['status']='PASS'
            except Exception as e:rec['failure']=str(e)
            print(json.dumps(rec),flush=True);a.results.write_text(json.dumps(result,indent=2)+'\n')
        if session:
            result['tests'].append({'case':'network_privacy','status':'PASS' if not session[2] and not session[3] else 'FAIL','unexpected_requests':session[2],'page_errors':session[3]})
        if a.compare_python:
            prior=json.loads(a.compare_python.read_text());refs={x['case']:x for x in prior['tests']};keys=('status','result','output_exists','ids','formula_nodes','navigation','historical_ids','copied_fields','moves','new_entries','removed_entries')
            comparisons=[{'case':r['case'],'matches':all(r.get(k)==refs[r['case']].get(k) for k in keys)} for r in result['tests'] if r['case'] in refs]
            result['tests'].append({'case':'python_browser_equivalence','status':'PASS' if len(comparisons)==len(cases) and all(x['matches'] for x in comparisons) else 'FAIL','comparisons':comparisons})
    result['counts']=dict(Counter(x['status'] for x in result['tests']));a.results.write_text(json.dumps(result,indent=2)+'\n');return int(any(x['status']!='PASS' for x in result['tests']))
if __name__=='__main__':sys.exit(main())
