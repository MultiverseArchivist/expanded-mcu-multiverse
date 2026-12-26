"""Focused actual handler and signed-probe acceptance/observer logic; offline only."""
import copy
import hashlib
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import http.client
import http.server
import json
import qualification_https as tls
import browser_signed_probe as probe

class Framing(unittest.TestCase):
    def run_guard(self, rows, verb='GET'):
        with TemporaryDirectory() as d:
            Path(d,'index.html').write_text('synthetic')
            h=object.__new__(tls.BoundHandler)
            h.headers=http.client.parse_headers(BytesIO(('Host: 127.0.0.1:1234\r\n'+''.join(k+': '+v+'\r\n' for k,v in rows)+'\r\n').encode()))
            h.server=SimpleNamespace(server_port=1234)
            h.path='/index.html'; h.directory=d; h.send_error=Mock()
            with patch.object(http.server.SimpleHTTPRequestHandler,'do_'+verb) as action:
                getattr(h,'do_'+verb)()
                return action.call_count,h.send_error.call_args_list
    def test_valid_get_head(self):
        for verb in ('GET','HEAD'):
            for rows in ([],[('Content-Length','0')]):
                with self.subTest(verb=verb,rows=rows):
                    self.assertEqual(self.run_guard(rows,verb),(1,[]))
    def test_duplicate_lengths_both_orderings(self):
        for values in [('0','9'),('9','0'),('0','0'),('0',''),('','0')]:
            for verb in ('GET','HEAD'):
                with self.subTest(values=values,verb=verb):
                    calls,errors=self.run_guard([('Content-Length',values[0]),('cOnTeNt-LeNgTh',values[1])],verb)
                    self.assertEqual(calls,0);self.assertEqual(errors[0].args,(403,))
    def test_any_transfer_encoding(self):
        for vals in [('',),('chunked',),('','chunked'),('chunked',''),('',''),('identity',)]:
            for verb in ('GET','HEAD'):
                with self.subTest(vals=vals,verb=verb):
                    calls,errors=self.run_guard([('Transfer-Encoding',v) for v in vals],verb)
                    self.assertEqual(calls,0);self.assertEqual(errors[0].args,(403,))
    def test_malformed_single_length(self):
        for v in ('','00','+0','-0','0, 0','0 ','9','0\r\n 0'):
            with self.subTest(v=v):
                calls,errors=self.run_guard([('Content-Length',v)])
                self.assertEqual(calls,0);self.assertEqual(errors[0].args,(403,))
    def test_malformed_header_population(self):
        for rows in ([('Transfer-Encoding ','chunked')],[('Content-Length ','9')],[('Invalid Header','value'),('Transfer-Encoding','chunked')]):
            calls,errors=self.run_guard(rows);self.assertEqual(calls,0);self.assertEqual(errors[0].args,(403,))
    def test_mixed_framing(self):
        for rows in ([('Transfer-Encoding',''),('Content-Length','0')],[('Content-Length','0'),('Transfer-Encoding','chunked')]):
            calls,errors=self.run_guard(rows);self.assertEqual(calls,0);self.assertEqual(errors[0].args,(403,))

BASE='https://127.0.0.1:1234/'
NAME='synthetic.xlsx'
def case_fixture(case):
    high={'sequence':4,'payloadSha256':'a'*64} if case in probe.HIGH_WATER_CASES else None
    c={'expected_target_sha256':'b'*64,'expected_target_size':10,'expected_high_water':high,
       'expected_package_sha256': ('c'*64 if case=='wrong-digest' else 'b'*64) if high else None}
    result={'requests':[],'responses':[],'observations':[],'lock_events':[]}
    expected=probe.CASES[case]
    redirect=BASE+'releases/latest.json' if case=='same-origin-redirect' else 'https://127.0.0.1:1/invalid' if case=='other-origin-redirect' else None
    n=2 if case=='concurrent' else 1
    def request(url,tab,phase,location=None):
        result['requests'].append(dict(url=url,allowed=True,method='GET',tab=tab,phase=phase,
                                       decision='redirect' if location else 'continue',location=location))
        result['responses'].append(dict(url=url,status=302 if location else 200,tab=tab,phase=phase))
    for i in range(n):
        for phase in ('initial','acquire'):
            request(BASE+'releases/latest.signed.json',i,phase,redirect)
            if high and phase=='acquire':request(BASE+'releases/'+NAME+'?sha256='+c['expected_package_sha256'],i,phase)
        result['observations'].append(dict(tab=i,before=None,after_initial=high,after=high,
            initial={'ok':high is not None,'error':None if high else 'TypeError' if redirect else expected},
            acquisition={'file':{'name':NAME,'size':10,'sha256':'b'*64} if expected is None else None,
                         'error':'TypeError' if redirect else expected},
            denied_writes=2 if case=='storage-denied' else 0))
    if n==2:
        result['two_tab_metadata_overlap']=True
        for phase in ('initial','acquire'):
            for tab in range(n):
                for ev in ('enter','exit'):result['lock_events'].append(dict(tab=tab,phase=phase,name=probe.KEY,event=ev))
    return c,result

class Reconciliation(unittest.TestCase):
    def check(self,case,c,r):probe.check_result(case,c,NAME,BASE,r)
    def test_all_nine_case_contracts(self):
        for case in probe.CASES:
            with self.subTest(case=case):self.check(case,*case_fixture(case))
    def reject(self,case,mutate):
        c,r=case_fixture(case);mutate(r)
        with self.assertRaises((ValueError,KeyError,TypeError)):self.check(case,c,r)
    def test_generic_error_not_enough(self):
        self.reject('same-origin-redirect',lambda r:r['requests'][0].update(decision='continue',location=None))
        self.reject('bad-signature',lambda r:r['requests'].pop())
    def test_unexpected_package_before_rejection(self):
        self.reject('expired',lambda r:r['requests'].append(dict(r['requests'][0],url=BASE+'releases/'+NAME+'?sha256=None')))
    def test_duplicate_metadata_and_missing_package(self):
        self.reject('valid',lambda r:r['requests'].append(r['requests'][0]))
        self.reject('wrong-size',lambda r:r['requests'].pop())
    def test_wrong_method_origin_or_alias(self):
        for changes in ({'method':'HEAD'},{'allowed':False},{'url':BASE+'releases%2flatest.signed.json'}):
            self.reject('valid',lambda r:r['requests'][0].update(changes))
    def test_wrong_response(self):
        self.reject('valid',lambda r:r['responses'].pop())
        self.reject('wrong-digest',lambda r:r['responses'][-1].update(status=404))
    def test_storage_and_file_identity(self):
        self.reject('valid',lambda r:r['observations'][0].update(after={'sequence':3,'payloadSha256':'a'*64}))
        self.reject('expired',lambda r:r['observations'][0].update(after={'sequence':4}))
        self.reject('bad-signature',lambda r:r['observations'][0]['acquisition'].update(file={'name':NAME}))
        self.reject('valid',lambda r:r['observations'][0]['acquisition']['file'].update(name='wrong.xlsx'))
        self.reject('storage-denied',lambda r:r['observations'][0].update(denied_writes=0))
    def test_initial_and_phase_binding(self):
        self.reject('valid',lambda r:r['observations'][0].update(before={'sequence':4}))
        self.reject('valid',lambda r:r['requests'][0].update(phase='acquire'))
        self.reject('valid',lambda r:r['observations'][0].update(initial={'ok':True}))
    def test_concurrency_requires_order_not_overlap_only(self):
        self.reject('concurrent',lambda r:r.update(lock_events=[]))
        self.reject('concurrent',lambda r:r['lock_events'].__setitem__(1,r['lock_events'][2]))
        self.reject('concurrent',lambda r:r.update(two_tab_metadata_overlap=False))

class Receipt(unittest.TestCase):
    def test_exact_expected_state_and_digest(self):
        with TemporaryDirectory() as d:
            target=Path(d,NAME);target.write_bytes(b'x'*10)
            approval={'authorization':'AUTH','repository_manifest_sha256':'d'*64,'target_sha256':'b'*64}
            for case in probe.CASES:
                c,_=case_fixture(case)
                a=SimpleNamespace(case=case,engine='chromium',tls_receipt_sha256='e'*64)
                c.update(schema=2,scope='NONPRODUCTION-ONLY',case=case,engine='chromium',
                         authorization='AUTH',manifest_sha256='d'*64,tls_receipt_sha256='e'*64,
                         vector_evidence_sha256='f'*64)
                self.assertEqual(probe.validate_case(c,a,approval,target),c)
                for changes in ({'schema':1},{'expected_target_size':True},{'case':'other'},
                                {'expected_high_water':{'sequence':True,'payloadSha256':'a'*64}},
                                {'vector_evidence_sha256':'x'}):
                    with self.subTest(case=case,changes=changes),self.assertRaises(ValueError):
                        probe.validate_case({**c,**changes},a,approval,target)

class Deadline(unittest.TestCase):
    def test_deadline_no_kill_or_wait(self):
        worker=Mock();worker.poll.return_value=None
        now=[0.]
        result=probe.observe_worker(worker,0.25,lambda:now[0],lambda dt:now.__setitem__(0,now[0]+dt))
        self.assertEqual(result['terminal'],'UNKNOWN')
        for method in ('kill','terminate','wait','communicate'):getattr(worker,method).assert_not_called()
    def test_observed_exit_before_deadline(self):
        worker=Mock();worker.poll.return_value=0
        self.assertEqual(probe.observe_worker(worker,10,lambda:1)['exit_code'],0)
    def test_late_exit_rejected(self):
        worker=Mock();worker.poll.return_value=0
        times=iter([0,10])
        self.assertEqual(probe.observe_worker(worker,10,lambda:next(times))['status'],'HOLD')
    def test_remaining(self):
        self.assertEqual(probe.remaining_ms(100,lambda:0),30000)
        self.assertEqual(probe.remaining_ms(1,lambda:0),1000)
        with self.assertRaises(TimeoutError):probe.remaining_ms(1,lambda:1)
    def test_terminal_evidence(self):
        with TemporaryDirectory() as d:
            journal=Path(d,'journal');stderr=Path(d,'stderr');stderr.write_bytes(b'')
            observed={'status':'OBSERVED','terminal':'worker exited','exit_code':0}
            c,result=case_fixture('valid');result.update(status='PASS',closure=['context','browser','playwright','server'],
                  case='valid',case_contract=c,target_name=NAME,origin=BASE)
            rows=[{'event':'worker-started','pid':42,'parent':41,'deadline':100}]
            for field,kind in [('requests','request'),('responses','response'),('observations','tab-observation'),('lock_events','lock')]:
                rows.extend({'event':kind,'record':row} for row in result[field])
            rows.extend({'event':'closed','resource':x} for x in result['closure'])
            rows.append({'event':'result','result':result})
            for i,row in enumerate(rows):row['monotonic']=i+1
            data=''.join(json.dumps(x)+'\n' for x in rows);journal.write_text(data)
            def finish(o=observed):return probe.final_result(o,journal,stderr,42,41,100)
            self.assertEqual(finish()['status'],'PASS')
            journal.write_text(data.rstrip());self.assertEqual(finish()['status'],'HOLD')
            journal.write_text(data);stderr.write_text('error');self.assertEqual(finish()['status'],'HOLD')
            stderr.write_bytes(b'');journal.write_text(data+json.dumps(rows[-1])+'\n')
            self.assertEqual(finish()['status'],'HOLD')
            journal.write_text(data);self.assertEqual(finish({**observed,'exit_code':1})['status'],'HOLD')
            journal.write_text(''.join(json.dumps(x)+'\n' for x in rows[1:]))
            self.assertEqual(finish()['status'],'HOLD')
            journal.write_text(data);self.assertEqual(probe.final_result(observed,journal,stderr,43,41,100)['status'],'HOLD')
            rows[-1]['monotonic']=100
            journal.write_text(''.join(json.dumps(x)+'\n' for x in rows));self.assertEqual(finish()['status'],'HOLD')
    def test_unknown_does_not_read_worker_evidence(self):
        observed={'status':'HOLD','terminal':'UNKNOWN'}
        with patch.object(Path,'is_file',side_effect=AssertionError('unexpected read')):
            self.assertEqual(probe.final_result(observed,Path('/missing'),Path('/missing'),42,41,100),observed)

if __name__=='__main__':unittest.main(verbosity=2)
