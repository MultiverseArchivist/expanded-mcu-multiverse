"""Per-engine real TLS positive/negative probes; not executable without native authority.
Use independently pinned receipt for each fixture and actual separately approved browser
trust arrangement. No trust changes, browser downloads or certificate bypass.
"""
import argparse, json, os, sys
from pathlib import Path
from browser_guard import preflight, launch_options, verify_launched_browser
from qualification_https import https_server, TLS_CASES
from browser_observer import Observer, page_files, supervised

REFUSED={
    'untrusted-ca':('ERR_CERT_AUTHORITY_INVALID','SEC_ERROR_UNKNOWN_ISSUER','MOZILLA_PKIX_ERROR_SELF_SIGNED_CERT'),
    'wrong-san':('ERR_CERT_COMMON_NAME_INVALID','SSL_ERROR_BAD_CERT_DOMAIN'),
    'expired-leaf':('ERR_CERT_DATE_INVALID','SEC_ERROR_EXPIRED_CERTIFICATE')}

def main(journal):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--engine',choices=['chromium','firefox'],required=True)
    p.add_argument('--case',choices=sorted(TLS_CASES),required=True)
    p.add_argument('--tls-receipt',type=Path,required=True)
    p.add_argument('--tls-receipt-sha256',required=True)
    p.add_argument('--output',type=Path,required=True)
    a=p.parse_args(); root=Path(__file__).resolve().parents[2]
    approval=preflight(root)
    dest=a.output
    if not dest.is_absolute() or dest.parent!=dest.parent.resolve(strict=True) or dest.parent.is_relative_to(root) or dest.parent.stat().st_uid!=os.getuid() or dest.parent.stat().st_mode&0o077:
        p.error('Private owner-controlled evidence directory outside repo required')
    result={'case':a.case,'engine':a.engine,'approval':approval,'tls_receipt_sha256':a.tls_receipt_sha256,
            'status':'BLOCKED','records':[]}
    with dest.open('x',encoding='utf-8') as out:
        try:
            from playwright.sync_api import sync_playwright
            received=[]
            with https_server(root/'docs',a.tls_receipt,a.tls_receipt_sha256,approval,a.engine,a.case,received) as url, sync_playwright() as pw:
                browser=getattr(pw,a.engine).launch(**launch_options(a.engine))
                try:
                    result['browser_runtime']=verify_launched_browser(browser,a.engine)
                    watch=Observer(url,root/'docs',a.engine,journal,received,a.case);result['records']=watch.events
                    page=watch.open(browser);error=None
                    try:
                        try:
                            response=page.goto(url+'index.html',timeout=30000)
                        except Exception as e:
                            error=str(e)
                        if a.case=='trusted':
                            if error or not response or response.url!=url+'index.html' or response.status!=200: raise RuntimeError('Trusted HTTPS navigation unsuccessful: '+str(error))
                            page.locator('a[href*="_Distribution.zip?sha256="]').first.wait_for(timeout=15000)
                        elif not error or not any(c in error for c in REFUSED[a.case]):
                            raise RuntimeError('Not an affirmative case-specific TLS rejection: '+str(error))
                    finally:watch.close()
                    refused=REFUSED.get(a.case)
                    verdict=watch.judge({'load':['index.html'] if refused else page_files(root/'docs','index.html')},rejected=refused)
                    result.update(monitor=verdict,navigation_error=error)
                    if verdict['status']!='PASS': raise RuntimeError('Monitor: '+str(verdict))
                    result['status']='PASS'
                finally:browser.close()
        except Exception as e:
            result['status']='FAIL';result['error']=str(e)
        finally:json.dump(result,out,indent=2);out.write('\n')
    journal.add({'event':'runner-finished'})
    return 0 if result['status']=='PASS' else 1
if __name__=='__main__':sys.exit(main(supervised(__file__)))
