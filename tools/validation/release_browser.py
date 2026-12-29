"""SEC-01D focused synthetic browser tests for independently approved final v3.3.0 target."""
from pathlib import Path
import sys,json,hashlib,shutil,contextlib,traceback,argparse,importlib.metadata
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--root',required=True,type=Path)
parser.add_argument('--output',required=True,type=Path)
parser.add_argument('--engine',required=True,choices=['chromium','firefox'])
parser.add_argument('--executable',type=Path)
parser.add_argument('--tls-receipt',required=True,type=Path)
parser.add_argument('--tls-receipt-sha256',required=True)
sys.path.insert(0,str(Path(__file__).resolve().parent))
from browser_observer import Observer, page_files, signed_files, supervised
journal=supervised(__file__);a=parser.parse_args(); ROOT=a.root.resolve();base=a.output.resolve()
if base.is_relative_to(ROOT):parser.error('Evidence must remain outside the repository')
if ROOT != Path(__file__).resolve().parents[2]:parser.error('Use runner inside authenticated repository export')
sys.path.insert(0,str(ROOT/'tools/validation'))
import ce2c_regression as t
from qualification_https import https_server
from browser_guard import preflight, launch_options, verify_launched_browser, release_target
try:
 approval=preflight(ROOT,a.executable)
except Exception as e:
 print(str(e),file=sys.stderr);sys.exit(1)
base.mkdir(parents=True,mode=0o700,exist_ok=True)
import os
if base.stat().st_uid != os.getuid() or base.stat().st_mode & 0o077:parser.error('Use a private test-account-owned evidence directory')
expected=approval['target_sha256'];release,target=release_target(ROOT,expected);rel=ROOT/'docs/releases'
assert release['inventory']=={'main':732,'optional':115,'documentary':147,'future':18}
hist={pid:{'status':'On Hold' if pid=='DOC-000001' else 'Completed','completed_on':'2026-11-01','rating':7.25+i/4} for i,pid in enumerate(t.HIST)}
engine=a.engine;folder=base/engine;folder.mkdir(exist_ok=False); result={'engine':engine,'target_sha256':expected,'tests':[],'environment_preflight':approval,'distribution_sha256':release['distribution']['sha256'],'scope':'synthetic targeted acceptance only; not publication approval'};
def save(): (folder/'results.json').write_text(json.dumps(result,indent=2)+'\n')
with contextlib.ExitStack() as stack:
 try:
  from playwright.sync_api import sync_playwright
  result['playwright_version']=importlib.metadata.version('playwright');result['greenlet_version']=importlib.metadata.version('greenlet');assert result['playwright_version']=='1.66.1' and result['greenlet_version']=='3.5.6', 'Wrong dependency versions'
  import playwright
  manifest=Path(playwright.__file__).parent/'driver/package/browsers.json'
  if manifest.is_file():result['browser_manifest']=json.loads(manifest.read_text())
  received=[];url=stack.enter_context(https_server(ROOT/'docs',a.tls_receipt,a.tls_receipt_sha256,approval,engine,received=received));pw=stack.enter_context(sync_playwright())
  browser=getattr(pw,engine).launch(**launch_options(engine,a.executable));stack.callback(browser.close);result['browser_runtime']=verify_launched_browser(browser,engine); result['tls_receipt_sha256']=a.tls_receipt_sha256
 except Exception as e:result['tests'].append({'test':'startup','status':'BLOCKED','error':str(e)[:2000]});result['counts']={'PASS':0,'FAIL':0,'BLOCKED':1};save();sys.exit(1)
 for version,mode in [('3.2.0','latest'),('3.1.0','latest'),('3.0.0','local')]:
  rec={'test':version+' '+mode,'status':'FAIL'};result['tests'].append(rec);out=folder/(version+'.xlsx');report=folder/(version+'.json');download='releases/'+target.name+'?sha256='+expected;watch=Observer(url,ROOT/'docs',engine,journal,received,rec['test'],[*signed_files(ROOT/'docs'),download]);
  try:
   old=next(rel.glob('*_v'+version+'_*.xlsx'));src=folder/(version+'-synthetic-input.xlsx');progress={**hist,'MCU-000001':{'status':'Completed','completed_on':'2026-11-02','rating':8.5},'OPT-000001':{'status':'In Progress'}}
   if version=='3.1.0':progress['MCU-000728']={'status':'Completed','completed_on':'2026-11-03','rating':6.75}
   t.synthetic(old,src,progress);before={p:t.sha(p) for p in (old,src,target)}
   page=watch.open(browser)
   try:
    watch.goto('index.html');page.locator('a[href*="_Distribution.zip?sha256="]').first.wait_for(timeout=15000)
    watch.phase='upgrade page';watch.goto('update.html');watch.phase='select';page.locator('#old').set_input_files(src);assert page.locator('input[value=latest]').is_checked()
    if mode=='local':page.locator('input[value=local]').check();page.locator('#local').set_input_files(target);page.locator('#baseline').set_input_files(old)
    watch.settle();watch.phase='submit';page.locator('#run').click();page.locator('#results').wait_for(timeout=120000)
    watch.save('#report-link',report)
    assert page.locator('#file-link').is_visible(),report.read_text()[:1000]
    names=[page.locator(x).get_attribute('download') for x in ('#report-link','#file-link')];watch.save('#file-link',out)
   finally:watch.close()
   data=json.loads(report.read_text());rec.update(t.structural_verify(target,out,progress));assert {e['id'] for e in data['historical_progress']}==set(t.HIST);assert all(set(e['copied_fields'])=={'status','rating','completed_on'} for e in data['historical_progress']);assert not data['removed'];
   assert {x['id'] for x in data['moved']}==t.TARGETS[expected]['moves'][version]
   assert all(t.sha(p)==h for p,h in before.items())
   rec['monitor']=watch.judge({'load':page_files(ROOT/'docs','index.html'),'upgrade page':page_files(ROOT/'docs','update.html'),'select':[],'submit':[*signed_files(ROOT/'docs'),*([download] if mode=='latest' else [])]},names);assert rec['monitor']['status']=='PASS',str(rec['monitor'])
   rec.update(status='PASS',report_result=data['result'],moves=data['moved'],historical_ids=t.HIST,copied_fields=data['copied_fields'],inputs_unchanged=True,output_sha256=t.sha(out),report_sha256=t.sha(report))
  except Exception as e:
   rec['failure']=str(e);rec['trace']=traceback.format_exc()[-2500:]
   if 'ERR_BLOCKED_BY_ADMINISTRATOR' in str(e):rec['status']='BLOCKED'
  finally:rec['records']=watch.events;save();print(engine,version,rec['status'],rec.get('failure',''),flush=True)
result['counts']={s:sum(x['status']==s for x in result['tests']) for s in ('PASS','FAIL','BLOCKED')};save();stack.close();journal.add({'event':'runner-finished'});sys.exit(0 if all(x['status']=='PASS' for x in result['tests']) else 1)
