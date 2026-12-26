"""Guarded NONPRODUCTION signed browser qualification. No key/trust creation.
The attended supervisor has an independent finite deadline; never kills or retries
a worker. UNKNOWN requires separately authorized recovery. Native execution withheld.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from urllib.parse import unquote, urlsplit

from browser_guard import preflight, launch_options, verify_launched_browser, release_target
from qualification_https import https_server, origin_allowed, fixed_file, HEX
from successor_gate import strict_json

CASES = {'valid': None, 'bad-signature': 'signature-invalid', 'wrong-size': 'size-mismatch',
         'wrong-digest': 'digest-mismatch', 'expired': 'expired', 'same-origin-redirect': 'network',
         'other-origin-redirect': 'network', 'storage-denied': 'storage-unavailable', 'concurrent': None}
PACKAGE_CASES = {'valid', 'wrong-size', 'wrong-digest', 'concurrent'}
HIGH_WATER_CASES = PACKAGE_CASES
KEY = 'mcu.release.highWater.v1:community'
TRIAL_SECONDS = 180
MAX_EVIDENCE = 16 * 1024 * 1024

def need(ok, reason):
    if not ok:
        raise ValueError(reason)

def remaining_ms(deadline, clock=time.monotonic):
    remaining = deadline - clock()
    if remaining <= 0:
        raise TimeoutError('Overall trial deadline reached')
    return max(1, min(30000, int(remaining * 1000)))

def validate_case(c, a, approval, target):
    fields = {'schema','scope','case','engine','authorization','manifest_sha256','tls_receipt_sha256',
              'expected_target_sha256','expected_target_size','vector_evidence_sha256',
              'expected_high_water','expected_package_sha256'}
    need(type(c) is dict and set(c)==fields and type(c['schema']) is int and c['schema']==2,
         'Case receipt schema 2 required')
    need(c['scope']=='NONPRODUCTION-ONLY' and c['case']==a.case and c['engine']==a.engine
         and c['authorization']==approval['authorization']
         and c['manifest_sha256']==approval['repository_manifest_sha256']
         and c['tls_receipt_sha256']==a.tls_receipt_sha256
         and c['expected_target_sha256']==approval['target_sha256']
         and type(c['expected_target_size']) is int and c['expected_target_size']==target.stat().st_size
         and c['expected_target_size']>0 and type(c['vector_evidence_sha256']) is str
         and HEX.fullmatch(c['vector_evidence_sha256']), 'Case receipt identity mismatch')
    high = c['expected_high_water']
    if a.case in HIGH_WATER_CASES:
        need(type(high) is dict and set(high)=={'sequence','payloadSha256'}
             and type(high['sequence']) is int and 1<=high['sequence']<=2147483647
             and type(high['payloadSha256']) is str and HEX.fullmatch(high['payloadSha256']),
             'Independent expected high-water record required')
        signed = c['expected_package_sha256']
        need(type(signed) is str and HEX.fullmatch(signed), 'Independent signed package digest required')
        need((signed!=c['expected_target_sha256']) == (a.case=='wrong-digest'),
             'Incorrect case-specific package digest relation')
    else:
        need(high is None and c['expected_package_sha256'] is None, 'Unexpected expected state for rejection')
    return c

def check_result(case, c, target_name, base, result):
    """Exact per-tab/per-phase request and state evidence, independent of generic error."""
    n = 2 if case=='concurrent' else 1
    tabs = result['observations']
    need(type(tabs) is list and len(tabs)==n, 'Incomplete tab population')
    meta = base+'releases/latest.signed.json'
    package = base+'releases/'+target_name+'?sha256='+str(c['expected_package_sha256'])
    redirect = (base+'releases/latest.json' if case=='same-origin-redirect'
                else 'https://127.0.0.1:1/invalid') if case.endswith('redirect') else None
    rows = result['requests']
    need(all(r['allowed'] is True for r in rows), 'Unexpected origin or request method')
    release_rows = [r for r in rows if unquote(urlsplit(r['url']).path).startswith('/releases/')]
    responses=result['responses']
    for r in responses:
        need(r['url'] in (meta,package) and r['status'] in (200,302) and r['phase'] in ('initial','acquire')
             and type(r['tab']) is int and 0<=r['tab']<n,'Unexpected release response')
    for r in release_rows:
        need(r['url'] in (meta,package) and r['method']=='GET' and type(r['tab']) is int
             and 0<=r['tab']<n and r['phase'] in ('initial','acquire'), 'Unexpected release request')
    def outcome(ob, expected):
        need(type(ob) is dict and set(ob)=={'file','error'}, 'Incomplete outcome')
        if expected is None:
            need(ob['error'] is None and ob['file']=={'name':target_name,'size':c['expected_target_size'],
                 'sha256':c['expected_target_sha256']}, 'Verified File identity mismatch')
        else:
            need(ob['file'] is None and (ob['error'] in ('TypeError','redirected') if expected=='network'
                 else ob['error']==expected), 'Incorrect rejection or unexpected File')
    for i, ob in enumerate(tabs):
        need(ob['tab']==i and ob['before'] is None and ob['after_initial']==c['expected_high_water']
             and ob['after'] == c['expected_high_water'], 'High-water state incomplete or different')
        initial_expected = None if case in PACKAGE_CASES else CASES[case]
        need(type(ob['initial']) is dict and set(ob['initial'])=={'ok','error'},'Incomplete initial outcome')
        need(ob['initial']=={'ok':initial_expected is None,'error':None}
             if initial_expected is None else
             ob['initial'].get('ok') is False and
             (ob['initial'].get('error') in ('TypeError','redirected') if initial_expected=='network'
              else ob['initial'].get('error')==initial_expected), 'Initial refresh outcome mismatch')
        outcome(ob['acquisition'], CASES[case])
        for phase in ('initial','acquire'):
            subset=[r for r in release_rows if r['tab']==i and r['phase']==phase]
            metadata=[r for r in subset if r['url']==meta]
            packages=[r for r in subset if r['url']==package]
            need(len(metadata)==1 and len(packages)==int(phase=='acquire' and case in PACKAGE_CASES),
                 'Wrong case-specific metadata/package GET count')
            need(metadata[0]['decision']==('redirect' if redirect else 'continue')
                 and metadata[0].get('location')==redirect
                 and all(r['decision']=='continue' for r in packages), 'Request action evidence mismatch')
            replies=[r for r in responses if r['tab']==i and r['phase']==phase]
            meta_replies=[r for r in replies if r['url']==meta]
            package_replies=[r for r in replies if r['url']==package]
            # A redirect-error fetch may suppress the response event, but actual
            # fulfilled 302 injection and no target request are mandatory.
            need((len(meta_replies)<=1 and all(r['status']==302 for r in meta_replies)) if redirect else
                 len(meta_replies)==1 and meta_replies[0]['status']==200,'Metadata response evidence missing')
            need(len(package_replies)==len(packages) and all(r['status']==200 for r in package_replies),
                 'Package response evidence missing')
        need(ob['denied_writes']==(2 if case=='storage-denied' else 0),
             'Storage denial injection not affirmatively exercised')
    if case=='concurrent':
        need(result.get('two_tab_metadata_overlap') is True, 'No two-tab acquisition overlap')
        # Actual browser lock callbacks, instrumented only at the wrapper boundary.
        # This establishes observed ordered critical sections, not the complete native lock implementation.
        events=result.get('lock_events',[])
        active=None; started=set(); completed=set()
        for e in events:
            identity=(e['tab'],e['phase'])
            need(e['name']==KEY and identity in {(i,p) for i in range(n) for p in ('initial','acquire')},
                 'Unexpected lock identity')
            if e['event']=='enter':
                need(active is None and identity not in started, 'Overlapping or duplicate lock callback')
                active=identity;started.add(identity)
            elif e['event']=='exit':
                need(active==identity and identity not in completed, 'Unmatched lock exit')
                active=None;completed.add(identity)
            else: raise ValueError('Unknown lock event')
        need(active is None and len(completed)==4 and completed==started, 'Incomplete lock lifecycle')

def observe_worker(worker, deadline, clock=time.monotonic, pause=time.sleep):
    """Actual supervisor polling logic; no wait/kill/terminate/retry on uncertainty."""
    while True:
        if clock()>=deadline:
            return {'status':'HOLD','terminal':'UNKNOWN','reason':'overall deadline exceeded'}
        code=worker.poll()
        if code is not None:
            # Reject a terminal observation obtained at or beyond the deadline.
            if clock()>=deadline:
                return {'status':'HOLD','terminal':'UNKNOWN','reason':'late terminal observation','exit_code':code}
            return {'status':'OBSERVED','terminal':'worker exited','exit_code':code}
        pause(min(0.1,max(0,deadline-clock())))

def emit(row):
    print(json.dumps(row,separators=(',',':')),flush=True)
    os.fsync(sys.stdout.fileno())

def trial(a, deadline, parent):
    """Worker only. Keep incomplete closure distinct from affirmative normal closure."""
    result={'case':a.case,'engine':a.engine,'status':'HOLD','requests':[],'observations':[],
            'lock_events':[],'responses':[],'closure':[]}
    def guard():
        need(os.getppid()==parent,'Supervisor absent')
        return remaining_ms(deadline)
    def event(kind, **values):
        emit({'event':kind, 'monotonic':time.monotonic(), **values})
    try:
        guard();event('worker-started',pid=os.getpid(),parent=parent,deadline=deadline)
        root=Path(__file__).resolve().parents[2];approval=preflight(root)
        _,target=release_target(root,approval['target_sha256'])
        raw=fixed_file(a.case_receipt,a.case_receipt.parent).read_bytes()
        need(len(raw)<=16384 and hashlib.sha256(raw).hexdigest()==a.case_receipt_sha256,'Independent case receipt pin mismatch')
        c=validate_case(strict_json(raw),a,approval,target)
        result.update(approval=approval,case_receipt_sha256=a.case_receipt_sha256,tls_receipt_sha256=a.tls_receipt_sha256,
                      case_contract=c,target_name=target.name)
        guard()
        from playwright.sync_api import sync_playwright
        # Explicit lifecycle: never claim cleanup or initiate context closure on an unsettled acquisition.
        server=https_server(root/'docs',a.tls_receipt,a.tls_receipt_sha256,approval,a.engine)
        url=server.__enter__();result['origin']=url;event('server-started',url=url)
        guard();pw=sync_playwright().start()
        guard();browser=getattr(pw,a.engine).launch(timeout=guard(),**launch_options(a.engine))
        event('browser-started')
        result['runtime']=verify_launched_browser(browser,a.engine)
        guard();ctx=browser.new_context(service_workers='block',ignore_https_errors=False)
        pages=[];phase='initial';pending=[];barrier={'initial':set(),'acquire':set()}
        def index(page):
            return pages.index(page)
        def lock(source, name, action):
            row={'tab':index(source['page']),'phase':phase,'name':name,'event':action}
            result['lock_events'].append(row);event('lock',record=row)
        if a.case=='concurrent':
            ctx.expose_binding('__probeLockEvent',lock)
        # Record initial storage before site.js executes. Denial is fixture injection,
        # not proof of underlying OS/browser policy.
        init="""(()=>{const k='mcu.release.highWater.v1:community';
        window.__probeBefore=localStorage.getItem(k);window.__probeDenied=0;"""
        if a.case=='storage-denied':
            init+="""const original=Storage.prototype.setItem;Storage.prototype.setItem=function(k,v){
            if(this===localStorage&&k==='mcu.release.highWater.v1:community'){window.__probeDenied++;throw new DOMException('fixture storage denied','SecurityError')}return original.call(this,k,v)};"""
        if a.case=='concurrent':
            init+="""const original=navigator.locks.request.bind(navigator.locks);
            navigator.locks.request=function(name,action){return original(name,async lock=>{
              await window.__probeLockEvent(name,'enter');try{return await action(lock)}
              finally{await window.__probeLockEvent(name,'exit')}})};"""
        ctx.add_init_script(init+"})()")
        meta=url+'releases/latest.signed.json'
        def route(rt):
            guard();q=rt.request
            allowed=origin_allowed(url,q.url,q.method,q.post_data)
            row={'url':q.url,'method':q.method,'allowed':allowed,'tab':index(q.frame.page),'phase':phase,
                 'decision':'continue','location':None}
            if not allowed: row['decision']='abort'
            elif a.case.endswith('redirect') and q.url==meta:
                row['decision']='redirect';row['location']=url+'releases/latest.json' if a.case=='same-origin-redirect' else 'https://127.0.0.1:1/invalid'
            result['requests'].append(row);event('request',record=row)
            if not allowed:rt.abort();return
            if row['decision']=='redirect':rt.fulfill(status=302,headers={'location':row['location']});return
            if a.case=='concurrent' and q.url==meta and len(barrier[phase])<2:
                need(row['tab'] not in barrier[phase],'Duplicate metadata request at barrier')
                barrier[phase].add(row['tab']);pending.append(rt)
                if len(barrier[phase])==2:
                    if phase=='acquire':result['two_tab_metadata_overlap']=True
                    for item in pending:guard();item.continue_()
                    pending.clear()
                return
            rt.continue_()
        def response_evidence(response):
            if unquote(urlsplit(response.url).path).startswith('/releases/'):
                row={'url':response.url,'status':response.status,'tab':index(response.request.frame.page),'phase':phase}
                result['responses'].append(row);event('response',record=row)
        ctx.on('response',response_evidence)
        ctx.route('**/*',route)
        for _ in range(2 if a.case=='concurrent' else 1):
            guard();pages.append(ctx.new_page())
        for page in pages:
            response=page.goto(url+'update.html',wait_until='domcontentloaded',timeout=guard())
            need(response is not None and response.ok,'Navigation unsuccessful')
        def begin(page, expression):
            guard();page.evaluate(expression)  # launch only; no returned promise
        def settled(page, property_name):
            page.wait_for_function('name=>window[name]!==undefined',arg=property_name,timeout=guard())
            guard();return page.evaluate('name=>window[name]',property_name)
        for page in pages:
            begin(page,"()=>{window.CommunityRelease.latest.then(()=>{window.__initial={ok:true,error:null}},e=>{window.__initial={ok:false,error:e.code||e.name}})}")
        initial=[]
        for page in pages:
            ob=settled(page,'__initial')
            guard();storage=page.evaluate("()=>({before:window.__probeBefore,after:localStorage.getItem('"+KEY+"')})")
            initial.append((ob,storage))
        phase='acquire'
        for page in pages:
            begin(page,"""()=>{(async()=>{let f;try{f=await CommunityRelease.latestWorkbook();
            if(!(f instanceof File)){window.__acquisition={file:null,error:'not-a-File'};return}
            const b=await crypto.subtle.digest('SHA-256',await f.arrayBuffer());
            window.__acquisition={file:{name:f.name,size:f.size,sha256:Array.from(new Uint8Array(b),x=>x.toString(16).padStart(2,'0')).join('')},error:null}
            }catch(e){window.__acquisition={file:f instanceof File?{name:f.name,size:f.size}:null,error:e.code||e.name}}})()}""")
        def decode(raw):return None if raw is None else strict_json(raw.encode())
        for i,page in enumerate(pages):
            ob=settled(page,'__acquisition')
            guard();storage=page.evaluate("()=>({after:localStorage.getItem('"+KEY+"'),denied:window.__probeDenied})")
            row={'tab':i,'initial':initial[i][0],'before':decode(initial[i][1]['before']),
                 'after_initial':decode(initial[i][1]['after']),'after':decode(storage['after']),
                 'denied_writes':storage['denied'],'acquisition':ob}
            result['observations'].append(row);event('tab-observation',record=row)
        guard();need(not pending,'Pending route state')
        # All acquisition promises have settled. Normal close and drain are still
        # bounded by the independent supervisor, and recorded individually.
        for label,close in [('context',ctx.close),('browser',browser.close),('playwright',pw.stop),
                            ('server',lambda:server.__exit__(None,None,None))]:
            guard();close();guard();result['closure'].append(label);event('closed',resource=label)
        check_result(a.case,c,target.name,url,result);guard()
        result['status']='PASS'
    except Exception as e:
        result['status']='FAIL' if result['closure']==['context','browser','playwright','server'] else 'HOLD'
        result['error']=repr(e)
    event('result',result=result)
    return 0 if result['status']=='PASS' else 1

def durable_json(f,row):
    f.write(json.dumps(row,indent=2)+'\n');f.flush();os.fsync(f.fileno())

def final_result(observed, journal, stderr, worker_pid, supervisor_pid, deadline):
    if observed['status']!='OBSERVED':return observed
    if not journal.is_file() or journal.stat().st_size>MAX_EVIDENCE or not stderr.is_file() or stderr.stat().st_size>MAX_EVIDENCE:
        return {**observed,'status':'HOLD','reason':'Missing or oversized worker evidence'}
    try:
        raw=journal.read_bytes()
        need(raw.endswith(b'\n'),'Incomplete journal')
        rows=[strict_json(line) for line in raw.splitlines()]
        need(rows and rows[-1]['event']=='result' and sum(r['event']=='result' for r in rows)==1,'Unique terminal result absent')
        need(rows[0]['event']=='worker-started' and rows[0]['pid']==worker_pid and rows[0]['parent']==supervisor_pid
             and rows[0]['deadline']==deadline,'Worker lifecycle identity mismatch')
        times=[r['monotonic'] for r in rows]
        need(all(type(t) in (int,float) and 0<t<deadline for t in times) and times==sorted(times),
             'Unbound or late journal timing')
        result=rows[-1]['result']
        need(result['status']=='PASS' and observed['exit_code']==0 and
             result['closure']==['context','browser','playwright','server'],'Worker failed or closure incomplete')
        need([r['resource'] for r in rows if r['event']=='closed']==result['closure'],'Closure journal mismatch')
        for kind,field in [('request','requests'),('response','responses'),('tab-observation','observations'),('lock','lock_events')]:
            need([r['record'] for r in rows if r['event']==kind]==result[field],'Worker journal population mismatch: '+kind)
        check_result(result['case'],result['case_contract'],result['target_name'],result['origin'],result)
        need(not stderr.read_bytes(),'Unexpected worker stderr')
        return {**observed,'status':'PASS','worker_result':result,'journal_sha256':hashlib.sha256(raw).hexdigest(),
                'stderr_sha256':hashlib.sha256(b'').hexdigest(),
                'qualification_limit':'Native independent descendant/environment terminal verification still required'}
    except Exception as e:
        return {**observed,'status':'HOLD','reason':repr(e)}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--engine',required=True,choices=['chromium','firefox'])
    p.add_argument('--case',required=True,choices=CASES)
    p.add_argument('--tls-receipt',required=True,type=Path)
    p.add_argument('--tls-receipt-sha256',required=True)
    p.add_argument('--case-receipt',required=True,type=Path)
    p.add_argument('--case-receipt-sha256',required=True)
    p.add_argument('--output',required=True,type=Path)
    p.add_argument('--_worker',nargs=2,help=argparse.SUPPRESS)
    a=p.parse_args();root=Path(__file__).resolve().parents[2];dest=a.output
    if (not dest.is_absolute() or dest.parent!=dest.parent.resolve(strict=True) or dest.parent.is_relative_to(root)
        or dest.parent.stat().st_uid!=os.getuid() or dest.parent.stat().st_mode&0o077):
        p.error('Private evidence root required')
    if a._worker:
        deadline,parent=float(a._worker[0]),int(a._worker[1])
        need(os.getppid()==parent and 0<deadline-time.monotonic()<=TRIAL_SECONDS,'Invalid supervisor context')
        return trial(a,deadline,parent)
    journal=dest.with_name(dest.name+'.journal.jsonl');stderr=dest.with_name(dest.name+'.stderr')
    intent=dest.with_name(dest.name+'.intent.json')
    deadline=time.monotonic()+TRIAL_SECONDS
    # Exclusive output identities; reserve intent before any worker launch.
    with intent.open('x',encoding='utf-8') as f:
        durable_json(f,{'case':a.case,'engine':a.engine,'deadline_monotonic':deadline,'supervisor_pid':os.getpid(),
                        'case_receipt_sha256':a.case_receipt_sha256,'tls_receipt_sha256':a.tls_receipt_sha256})
    with dest.open('x',encoding='utf-8') as f:
        result={'status':'HOLD','terminal':'UNKNOWN'}
        try:
            with journal.open('xb') as out,stderr.open('xb') as err:
                remaining_ms(deadline)
                worker=subprocess.Popen([sys.executable,'-B',str(Path(__file__).resolve()),*sys.argv[1:],
                                         '--_worker',str(deadline),str(os.getpid())],
                                        stdin=subprocess.DEVNULL,stdout=out,stderr=err,start_new_session=True)
                result['worker_pid']=worker.pid
                observed=observe_worker(worker,deadline)
                result.update(final_result(observed,journal,stderr,worker.pid,os.getpid(),deadline))
                if result['status']=='PASS':
                    actual=result['worker_result']
                    raw=fixed_file(a.case_receipt,a.case_receipt.parent).read_bytes()
                    need(len(raw)<=16384 and hashlib.sha256(raw).hexdigest()==a.case_receipt_sha256
                         and strict_json(raw)==actual['case_contract'],'Independent case receipt changed or mismatched')
                    if (time.monotonic()>=deadline or actual['case']!=a.case or actual['engine']!=a.engine
                        or actual['case_receipt_sha256']!=a.case_receipt_sha256 or actual['tls_receipt_sha256']!=a.tls_receipt_sha256):
                        result['status']='HOLD';result['reason']='terminal identity or deadline mismatch'
        except BaseException as e:result['status']='HOLD';result['reason']=repr(e)
        durable_json(f,result)
    return 0 if result['status']=='PASS' else 1

if __name__=='__main__':raise SystemExit(main())
