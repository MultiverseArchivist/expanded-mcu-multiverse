#!/usr/bin/env python3
"""Generate disposable synthetic fixtures and exercise the two migration engines."""
import argparse, contextlib, datetime, functools, io, json, shutil, subprocess, sys, tempfile, threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
from zipfile import ZipFile, ZIP_DEFLATED
import xml.etree.ElementTree as ET
from validate import ROOT, HERE, PROFILE, Workbook, N, require, sha, public_gate
from security_fixtures import generate as security_fixtures, security_cases, NEGATIVE, verify_rejection

EXPECTED=json.loads((HERE/'fixture_v300_v310.json').read_text())
OLD_NAME=next(n for n in PROFILE['approved_workbooks'] if '_v3.0.0_' in n)
TARGET_NAME=next(n for n in PROFILE['approved_workbooks'] if '_v3.1.0_' in n)

def rewrite(src,dest,updates):
    """Test fixture only: change existing input cells; never modify public assets."""
    w=Workbook(src.read_bytes(),PROFILE['approved_workbooks'][src.name]); replacements={}
    for pid,fields in updates.items():
        sheet,row,_=w.index[pid]; part=w.sheets[sheet]; tree=w.trees[part]; replacements[part]=tree
        for field,value in fields.items():
            col=w.fields[sheet][field]; cells=w.rows[sheet][row]; c=cells.get(col)
            require(c is not None,'Expected fixture input cell missing')
            for ch in list(c):c.remove(ch)
            c.attrib.pop('t',None)
            if isinstance(value,(int,float)):ET.SubElement(c,N+'v').text=str(value)
            else:
                c.set('t','inlineStr'); ET.SubElement(ET.SubElement(c,N+'is'),N+'t').text=value
    with ZipFile(dest,'w',ZIP_DEFLATED) as z:
        for part,data in w.parts.items():z.writestr(part,ET.tostring(replacements[part],encoding='utf-8',xml_declaration=True) if part in replacements else data)

def fixtures(root,tmp,kit=None):
    rel=root/'docs/releases'; old=rel/OLD_NAME; target=rel/TARGET_NAME
    if kit:
        from validate import verify_manifest
        paths={p.relative_to(kit).as_posix():p.read_bytes() for p in kit.rglob('*') if p.is_file() and p.name!='SHA256SUMS.txt'}
        verify_manifest((kit/'SHA256SUMS.txt').read_bytes(),paths)
        require((kit/'clean_baseline_v3.0.0.xlsx').read_bytes()==old.read_bytes(),'Acceptance baseline differs')
        return {'old':kit/'synthetic_progress_v3.0.0.xlsx','baseline':old,'target':target,'invalid':kit/'invalid.xlsx','duplicate_old':kit/'duplicate_old.xlsx','duplicate_target':kit/'duplicate_target.xlsx','contaminated':kit/'contaminated_target.xlsx'}
    source=tmp/'synthetic.xlsx'; data={pid:dict(fields) for pid,fields in EXPECTED['ids'].items()}
    # Use Excel date serial; migration must support equivalent date encodings.
    for f in data.values():
        if 'completed_on' in f:f['completed_on']=(datetime.date.fromisoformat(f['completed_on'])-datetime.date(1899,12,30)).days
    data[EXPECTED['review_override']['id']]['runtime']=EXPECTED['review_override']['old_planning_minutes']
    rewrite(old,source,data)
    duplicate_old=tmp/'duplicate_old.xlsx'; duplicate_target=tmp/'duplicate_target.xlsx'; contaminated=tmp/'contaminated.xlsx'; invalid=tmp/'invalid.xlsx'
    rewrite(old,duplicate_old,{'MCU-000002':{'id':'MCU-000001'}})
    rewrite(target,duplicate_target,{'MCU-000002':{'id':'MCU-000001'}})
    rewrite(target,contaminated,{'MCU-000001':{'status':'Completed'}})
    invalid.write_bytes(b'Not an XLSX file. Synthetic fixture.')
    return {'old':source,'baseline':old,'target':target,'invalid':invalid,'duplicate_old':duplicate_old,'duplicate_target':duplicate_target,'contaminated':contaminated}

def date(value):
    if not value:return ''
    try:return (datetime.datetime(1899,12,30)+datetime.timedelta(days=float(value))).date().isoformat()
    except ValueError:return value[:10]

def verify_output(data,target,report,with_baseline):
    profile=PROFILE['approved_workbooks'][TARGET_NAME]; w=Workbook(data,profile); base=Workbook(target.read_bytes(),profile)
    require(set(w.index)==set(base.index),'Output IDs differ')
    require(w.formulas==base.formulas,'Output formulas differ')
    require(w.calc(None)['populated_formula_caches']==0,'Stale formula caches')
    require(w.w.find('.//'+N+'workbookView').get('activeTab','0')=='0','Dashboard not active')
    normalized={}
    for pid,(sheet,row,personal) in w.index.items():
        require((sheet,row)==base.index[pid][:2],'Output row identity differs')
        fields=w.fields[sheet]; exp=EXPECTED['ids'].get(pid,{'status':'Not Started'} if fields['status'] else {})
        for k,v in personal.items():
            want=exp.get(k,''); actual=date(v) if k=='completed_on' else float(v) if k=='rating' and v else v
            require(actual==want,'Personal value mismatch: '+pid+' '+k)
        # Official content, formulas and cell styles must be preserved, independent of row order.
        wc=w.rows[sheet][row]; bc=base.rows[sheet][row]; personal_cols={fields[f] for f in PROFILE['personal_headers'] if fields[f]}
        require(set(wc)-personal_cols==set(bc)-personal_cols,'Official cell set differs')
        for col in set(bc)-personal_cols:
            require(w.value(wc[col])==base.value(bc[col]) and wc[col].get('s')==bc[col].get('s'),'Official content/style mismatch: '+pid+' '+col)
        normalized[pid]=[sheet,row,{k:date(v) if k=='completed_on' else float(v) if k=='rating' and v else v for k,v in personal.items()}]
    for sheet,key in PROFILE['inventory_sheets'].items():
        if key=='future':continue
        rows=[row for pid,(s,row,p) in w.index.items() if s==sheet and p.get('status')!='Completed']; want='C'+str(min(rows) if rows else 2)
        pane=w.trees[w.sheets[sheet]].find('.//'+N+'pane'); bp=base.trees[base.sheets[sheet]].find('.//'+N+'pane')
        require(pane.get('topLeftCell')==want and all(pane.get(k)==bp.get(k) for k in ('xSplit','ySplit','state')),'Opening position or frozen pane')
    for sheet in ['Dashboard','Marathon Hub','Version History']:
        require(ET.tostring(w.trees[w.sheets[sheet]].find(N+'sheetViews'))==ET.tostring(base.trees[base.sheets[sheet]].find(N+'sheetViews')),'Non-checklist navigation changed')
    for part in w.parts:
        if not part.startswith('xl/worksheets/') and part!='xl/workbook.xml':require(w.parts[part]==base.parts[part],'Non-worksheet package part changed')
    require(report['copied_fields']==EXPECTED['copied_fields'],'Unexpected copied fields')
    for name,expected in [('new_entries',EXPECTED['new_entries']),('removed',EXPECTED['removed']),('moved',EXPECTED['moved'])]:require(len(report[name])==expected,'Migration report '+name)
    if with_baseline:require(any(x.get('id')==EXPECTED['review_override']['id'] and x.get('field')=='old planning minutes' and x.get('old_value')=='999' for x in report['review']),'Runtime review missing')
    return sha(json.dumps(normalized,sort_keys=True).encode())

def verify_case_output(name,data,f,report,with_baseline):
    if name=='hyperlink_target':
        relation='xl/worksheets/_rels/sheet1.xml.rels'; sheet='xl/worksheets/sheet1.xml'
        with ZipFile(f['hyperlink_target']) as target, ZipFile(io.BytesIO(data)) as migrated:
            require(migrated.read(relation)==target.read(relation),'Ordinary worksheet hyperlink relationship changed')
            tree=ET.fromstring(migrated.read(sheet)); links=tree.find(N+'hyperlinks')
            original=ET.fromstring(target.read(sheet)).find(N+'hyperlinks')
            require(links is not None and ET.tostring(links)==ET.tostring(original),'Ordinary worksheet hyperlink element changed')
            require(len(links)==1,'Unexpected hyperlink fixture structure');tree.remove(links)
            buf=io.BytesIO()
            with ZipFile(buf,'w',ZIP_DEFLATED) as out:
                for n in migrated.namelist():
                    if n!=relation:out.writestr(n,ET.tostring(tree,encoding='utf-8',xml_declaration=True) if n==sheet else migrated.read(n))
            data=buf.getvalue()
    return verify_output(data,f['target'],report,with_baseline)

def cases(f):
    return [('automatic',f['old'],None,f['baseline'],None),('manual',f['old'],f['target'],f['baseline'],None),('without_baseline',f['old'],f['target'],None,None),('invalid_source',f['invalid'],f['target'],None,'invalid or unsupported'),('invalid_target',f['old'],f['invalid'],None,'invalid or unsupported'),('duplicate_source',f['duplicate_old'],f['target'],None,'duplicate IDs'),('duplicate_target',f['old'],f['duplicate_target'],None,'duplicate IDs'),('duplicate_baseline',f['old'],f['target'],f['duplicate_old'],'duplicate IDs'),('contaminated_target',f['old'],f['contaminated'],None,'fresh workbook')]+security_cases(f)

class Results:
    def __init__(self):self.rows=[]
    def add(self,name,status,detail=''):
        self.rows.append({'test':name,'status':status,'detail':detail}); print(status,name,detail,flush=True)
    def run(self,name,fn):
        try:self.add(name,'PASS',fn() or '')
        except Exception as e:
            blocked='ERR_BLOCKED_BY_ADMINISTRATOR' in str(e)
            self.add(name,'BLOCKED' if blocked else 'FAIL',f'{type(e).__name__}: {str(e)[:400]}')

def offline(root,tmp,f,results,selected=None):
    for name,old,target,baseline,reason in cases(f):
        if name=='automatic' or (selected and name not in selected):continue # offline utility has no automatic retrieval
        def execute():
            out=tmp/('output-'+name+'.xlsx'); report=tmp/('report-'+name+'.json'); args=[sys.executable,str(root/'tools/validation/test_only_target.py'),str(old),str(target),'--output',str(out),'--report',str(report)]
            if baseline:args+=['--old-baseline',str(baseline)]
            r=subprocess.run(args,capture_output=True,text=True,timeout=180); require(report.is_file(), f'Utility produced no report; exit {r.returncode}; {r.stderr[-500:]}'); data=json.loads(report.read_text())
            if reason:
                require(r.returncode==2 and not out.exists() and reason in data['result'],'Expected specific rejection without output'); verify_rejection(name,data); return {'result':data['result'],'error':data.get('error'),'error_context':data.get('error_context'),'exit':r.returncode,'output_exists':out.exists()}
            require(r.returncode==0 and out.exists(),'Offline migration failed')
            return verify_case_output(name,out.read_bytes(),f,data,bool(baseline))
        results.run('python/'+name,execute)

class Quiet(SimpleHTTPRequestHandler):
    def log_message(self,*a):pass

@contextlib.contextmanager
def server(docs):
    http=ThreadingHTTPServer(('127.0.0.1',0),functools.partial(Quiet,directory=str(docs)))
    thread=threading.Thread(target=http.serve_forever,daemon=True);thread.start()
    try:yield f'http://127.0.0.1:{http.server_port}/'
    finally:http.shutdown();http.server_close();thread.join()

def monitored_context(b,url,diag,tampered_path=None):
    """Single interceptor per context; record diagnostics before orderly teardown."""
    @contextlib.contextmanager
    def open_context():
        context=b.new_context(accept_downloads=True,locale='en-US',service_workers='block')
        origin=urlsplit(url)
        def route(rt):
            req=rt.request; u=urlsplit(req.url)
            try:
                if (u.scheme,u.netloc)!=(origin.scheme,origin.netloc) or req.method not in ('GET','HEAD') or req.post_data is not None:
                    diag['unexpected_requests'].append({'method':req.method,'url':req.url,'body_present':req.post_data is not None});rt.abort()
                elif tampered_path and u.path==tampered_path and not diag['tampered_responses']:
                    diag['tampered_responses']+=1;rt.fulfill(status=200,body=b'tampered')
                else:rt.continue_()
            except Exception as e:
                diag['route_errors'].append(str(e));raise
        try:
            context.route('**/*',route)
            page=context.new_page()
            page.on('pageerror',lambda e:diag['page_errors'].append(str(e)))
            page.on('requestfailed',lambda req:diag['request_failures'].append({'url':req.url,'failure':req.failure}))
            yield context,page
        finally:
            try:context.unroute_all(behavior='wait')
            finally:context.close()
    return open_context()

def diagnostics():
    return {'unexpected_requests':[],'page_errors':[],'route_errors':[],'request_failures':[],'tampered_responses':0}

def privacy_result(results,name,diag,strict_failures=False,exercise_ok=True):
    keys=['unexpected_requests','page_errors','route_errors']
    if strict_failures:keys.append('request_failures')
    status='FAIL' if any(diag[k] for k in keys) else 'PASS' if exercise_ok else 'BLOCKED'
    results.add(name,status,diag)

def interface(page,url,expect):
    page.goto(url+'update.html')
    expect(page.get_by_role('heading',name='Your privacy matters')).to_be_visible()
    expect(page.locator('#privacy-notice')).to_contain_text('not uploaded to a server')
    expect(page.locator('#privacy-notice')).to_contain_text('processed locally')
    require(page.locator('#privacy-notice').evaluate("el => !!(el.compareDocumentPosition(document.querySelector('#old')) & Node.DOCUMENT_POSITION_FOLLOWING)"),'Privacy must precede file selection')
    expect(page.get_by_role('radio',name='Latest Community Edition (recommended)')).to_be_checked()
    expect(page.locator('#latest-help')).to_contain_text('Automatically downloads and verifies')
    require('latest-help' in page.locator('input[value=latest]').get_attribute('aria-describedby').split(),'Automatic explanation not associated')
    page.get_by_text('How local processing and downloads work',exact=True).click()
    expect(page.get_by_text('Read the project privacy policy',exact=True)).to_be_visible()
    expect(page.locator('#privacy-notice details')).to_contain_text('hosting provider')
    for width in (320,768,1440):
        page.set_viewport_size({'width':width,'height':900})
        require(page.evaluate('document.documentElement.scrollWidth <= window.innerWidth + 1'),'Expanded privacy notice overflows at '+str(width)+'px')
    page.get_by_role('radio',name='Select a fresh workbook manually').check()
    expect(page.locator('#local')).to_be_visible()
    expect(page.locator('#local-help')).to_be_visible()
    return 'Privacy before file selection; automatic and manual modes explained; expanded notice reflow at 320/768/1440px'

def recovery(b,url,manifest,f,results,engine,expect):
    for case in ('checksum_rejection_manual_recovery','automatic_recovery'):
        diag=diagnostics(); tamper=case.startswith('checksum')
        def execute():
            with monitored_context(b,url,diag,'/releases/'+manifest['file'] if tamper else None) as (_,page):
                page.goto(url+'update.html',timeout=30000)
                page.locator('#old').set_input_files(f['old']);page.locator('#baseline').set_input_files(f['baseline']);page.locator('#run').click()
                if tamper:
                    expect(page.locator('#activity')).to_contain_text('could not be downloaded or verified',timeout=90000)
                    expect(page.locator('#file-link')).not_to_be_visible();expect(page.locator('input[value=local]')).to_be_checked();expect(page.locator('#run')).to_be_enabled()
                    require(diag['tampered_responses']==1,'No tampered response exercised')
                    page.locator('#local').set_input_files(f['target']);page.locator('#run').click()
                expect(page.locator('#results')).to_be_visible(timeout=90000)
                expect(page.locator('#file-link')).to_be_visible()
                with page.expect_download() as dl:page.locator('#report-link').click()
                report=json.loads(Path(dl.value.path()).read_text(encoding='utf-8'))
                with page.expect_download() as dl:page.locator('#file-link').click()
                return verify_case_output('manual',Path(dl.value.path()).read_bytes(),f,report,True)
        results.run(engine+'/'+case,execute)
        privacy_result(results,engine+'/'+case+'/network_privacy',diag,strict_failures=True,exercise_ok=results.rows[-1]['status']=='PASS')

def core_browser(b,url,manifest,f,results,engine,expect):
    diag=diagnostics(); first=len(results.rows)
    with monitored_context(b,url,diag) as (context,page):
        def homepage():
            page.goto(url);page.locator('[data-release=main]').first.wait_for()
            expect(page.locator('[data-release=main]').first).to_have_text(f"{manifest['inventory']['main']:,}")
            for key,n in manifest['inventory'].items():require(page.locator(f'[data-release={key}]').first.inner_text()==f'{n:,}','Rendered inventory mismatch')
            for key,want in [('workbook',manifest['sha256']),('distribution',manifest['distribution']['sha256'])]:
                link=page.locator(f'[data-release-file={key}]').first; href=link.get_attribute('href'); response=context.request.get(href); require(response.ok and sha(response.body())==want,'Live download hash mismatch')
        results.run(engine+'/homepage_downloads',homepage)
        def usability():
            # Exercise actual navigation and narrow-width reflow, not an accessibility certification.
            pages=['','getting-started.html','methodology.html','changelog.html','update.html']
            try:
                for width in (320,768,1440):
                    page.set_viewport_size({'width':width,'height':900})
                    for path in pages:
                        page.goto(url+path)
                        page.locator('main h1').wait_for()
                        require(page.locator('main h1').count()==1,'Expected one page heading')
                        page.keyboard.press('Tab')
                        require(page.locator('.skip').evaluate('(el)=>el===document.activeElement'),'Skip link is not first in tab order')
                        page.keyboard.press('Enter')
                        require(page.locator('#main').evaluate('(el)=>el===document.activeElement'),'Skip link does not focus main')
                        require(page.evaluate('document.documentElement.scrollWidth <= window.innerWidth + 1'),'Page horizontal overflow at '+str(width)+'px: '+path)
                        require(page.locator('nav a[aria-current=page]').count()==1,'Current page not identified')
                page.goto(url)
                page.get_by_role('navigation',name='Main navigation').get_by_role('link',name='Methodology').click()
                require(page.url.endswith('/methodology.html'),'Methodology must open its dedicated page')
                page.get_by_role('navigation',name='Main navigation').get_by_role('link',name='Getting Started').click()
                require(page.url.endswith('/getting-started.html'),'Getting Started must open its dedicated page')
                page.get_by_role('navigation',name='Main navigation').get_by_role('link',name='Update Workbook').click()
                require(page.get_by_label('Your existing Community workbook').count()==1,'Existing workbook label missing')
                require(page.locator('input[value=latest]').is_checked(),'Latest edition not selected by default')
                require(not page.locator('#baseline').is_visible(),'Advanced baseline should be collapsed by default')
                page.locator('input[value=local]').check()
                require(page.locator('#local').is_visible(),'Manual target input unavailable')
                return 'Five pages at 320/768/1440 CSS pixels; skip focus, navigation and form defaults'
            finally:page.set_viewport_size({'width':1280,'height':900})
        results.run(engine+'/usability_navigation_reflow',usability)
        def migrate_case(old,target,baseline,reason,name='automatic'):
            page.goto(url+'update.html');page.locator('#old').set_input_files(old)
            if target:page.locator('input[value=local]').check();page.locator('#local').set_input_files(target)
            if baseline:page.locator('#baseline').set_input_files(baseline)
            page.locator('#run').click();page.locator('#results').wait_for(timeout=90000)
            with page.expect_download() as dl:page.locator('#report-link').click()
            report=json.loads(Path(dl.value.path()).read_text()); require(page.locator('#file-link').is_visible()==(reason is None),'Unexpected output visibility')
            if reason:require(reason in report['result'],'Wrong rejection reason');verify_rejection(name,report);return {'result':report['result'],'error':report.get('error'),'error_context':report.get('error_context')}
            with page.expect_download() as dl:page.locator('#file-link').click()
            return verify_case_output(name,Path(dl.value.path()).read_bytes(),f,report,bool(baseline))
        for name,old,target,baseline,reason in cases(f):results.run(engine+'/'+name,lambda:migrate_case(old,target,baseline,reason,name))
    privacy_result(results,engine+'/network_privacy',diag,exercise_ok=all(row['status']=='PASS' for row in results.rows[first:]))

def browser(root,f,results,engine,executable,targeted=False):
    from browser_guard import preflight, launch_options, verify_launched_browser
    try:
        preflight(root, executable)
        if json.loads((root/'docs/releases/latest.json').read_text())['file'] != TARGET_NAME:
            raise RuntimeError('SEC-01D BLOCKED: historical browser harness does not target latest; use release_browser.py')
    except Exception as e:
        results.add(engine+'/suite','BLOCKED',str(e));return
    try:from playwright.sync_api import sync_playwright, expect
    except ImportError:results.add(engine+'/suite','BLOCKED','Install development-only Playwright dependency');return
    with server(root/'docs') as url, sync_playwright() as p:
        try:
            opts=launch_options(engine,executable)
            b=getattr(p,engine).launch(**opts)
            try: verify_launched_browser(b,engine)
            except Exception:
                b.close();raise
        except Exception as e:
            message=str(e); blocked=any(x in message for x in ('SEC-01D BLOCKED','ERR_BLOCKED_BY_ADMINISTRATOR',"Executable doesn't exist",'Host system is missing dependencies','Failed to launch'))
            results.add(engine+'/suite','BLOCKED' if blocked else 'FAIL',message[:400]);return
        try:
            manifest=json.loads((root/'docs/releases/latest.json').read_text())
            if not targeted:core_browser(b,url,manifest,f,results,engine,expect)
            diag=diagnostics()
            def check_interface():
                with monitored_context(b,url,diag) as (_,page):return interface(page,url,expect)
            results.run(engine+'/interface_communication',check_interface)
            privacy_result(results,engine+'/interface_communication/network_privacy',diag,exercise_ok=results.rows[-1]['status']=='PASS')
            recovery(b,url,manifest,f,results,engine,expect)
        finally:b.close()
        results.add(engine+'/browser_cleanup','PASS')

def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--root',type=Path,default=ROOT);parser.add_argument('--kit',type=Path);parser.add_argument('--browser',choices=['chromium','firefox']);parser.add_argument('--executable');parser.add_argument('--browser-only',action='store_true');parser.add_argument('--development',action='store_true',help='Explicit development-only gate; never a release acceptance result');parser.add_argument('--targeted',action='store_true',help='Run interface and recovery checks only; requires --browser-only');parser.add_argument('--results',type=Path);parser.add_argument('--case',action='append',choices=['manual','without_baseline','invalid_source','invalid_target','duplicate_source','duplicate_target','duplicate_baseline','contaminated_target',*NEGATIVE,'unsafe_source','unsafe_baseline','hyperlink_source','hyperlink_target']);args=parser.parse_args()
    results=Results();root=args.root.resolve()
    if args.targeted and not args.browser_only:parser.error('--targeted requires --browser-only')
    if args.browser_only and not args.browser:parser.error('--browser-only requires --browser')
    if args.case and args.browser:parser.error('--case applies to offline runs only')
    if args.browser and (args.development or args.kit or args.executable or root != ROOT):parser.error('SEC-01D: browser runs require the authenticated export, generated synthetic fixtures and locked browsers')
    if args.results and args.results.resolve().is_relative_to(root):parser.error('Write QA reports outside the candidate repository')
    def snapshot():return {p.relative_to(root).as_posix():sha(p.read_bytes()) for p in root.rglob('*') if p.is_file() and p.relative_to(root).parts[0]!='.git'}
    before_repo=snapshot()
    try:
        public_gate(root,development=args.development)
        with tempfile.TemporaryDirectory(prefix='mcu-regression-') as d:
            tmp=Path(d); f=fixtures(root,tmp,args.kit.resolve() if args.kit else None)
            if not args.targeted:f.update(security_fixtures(f['target'],f['old'],tmp))
            before={p:sha(p.read_bytes()) for p in f.values()}
            if not args.browser_only:offline(root,tmp,f,results,args.case)
            if args.browser:browser(root,f,results,args.browser,args.executable,args.targeted)
            else:results.add('browser/suite','NOT TESTED','Run with --browser chromium or firefox')
            results.run('input_integrity',lambda:require(all(sha(p.read_bytes())==h for p,h in before.items()),'Fixture or release source modified'))
    except Exception as e:results.add('setup','FAIL',str(e))
    results.run('repository_integrity',lambda:require(snapshot()==before_repo,'Repository changed during test'))
    summary={'validation_mode':'development only' if args.development else 'publication','scope':'targeted interface and recovery' if args.targeted else 'full regression','fixture':'accepted kit' if args.kit else 'generated synthetic v3.0.0 -> v3.1.0','tests':results.rows,'counts':{s:sum(x['status']==s for x in results.rows) for s in ('PASS','FAIL','BLOCKED','NOT TESTED')}}
    if args.results:args.results.write_text(json.dumps(summary,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(summary['counts']))
    return 1 if summary['counts']['FAIL'] or summary['counts']['BLOCKED'] else 0
if __name__=='__main__':sys.exit(main())
