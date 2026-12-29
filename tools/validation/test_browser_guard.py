"""Static SEC-01D guard negative tests; no browser, install, migration, network or VM operations."""
import copy
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import browser_guard as guard

DIGEST = 'a' * 64
GOOD_ENV = {'PATH': '/usr/bin:/bin', 'MCU_TEST_MODE': 'local-vm',
            'MCU_TEST_ISOLATION_CONFIRMED': 'yes', 'MCU_TEST_AUTHORIZATION': 'SEC-APPROVAL-001',
            **{k: DIGEST for k in ('MCU_TEST_MANIFEST_SHA256', 'MCU_TEST_TARGET_SHA256',
                                   'MCU_TEST_BROWSER_MANIFEST_SHA256', 'MCU_TEST_CACHE_SHA256')}}
GOOD_FACTS = {'system': 'Linux', 'machine': 'x86_64', 'python': (3, 12), 'implementation': 'CPython',
              'venv': True, 'optimized': False, 'uid': 1001, 'euid': 1001, 'groups': ['mcu-browser'],
              'no_new_privs': '1', 'cap_eff': 0, 'cap_prm': 0, 'cap_amb': 0, 'interfaces': ['lo'], 'loopback_up': True}

class GuardTests(unittest.TestCase):
    def test_valid_policy_double(self):
        guard.check_policy(GOOD_FACTS, GOOD_ENV)

    def test_reject_environment_facts(self):
        cases = [('system','Windows'),('machine','aarch64'),('python',(3,11)),('implementation','PyPy'),
                 ('venv',False),('optimized',True),('uid',0),('euid',0),('groups',['sudo']),('groups',['docker']),
                 ('no_new_privs','0'),('cap_eff',1),('cap_prm',1),('cap_amb',1),('interfaces',['lo','eth0']),
                 ('interfaces',[]),('loopback_up',False)]
        for key, value in cases:
            with self.subTest(key=key,value=value), self.assertRaises(RuntimeError):
                guard.check_policy({**GOOD_FACTS,key:value}, GOOD_ENV)

    def test_reject_missing_or_unsafe_approval(self):
        cases = [('MCU_TEST_MODE','windows'),('MCU_TEST_ISOLATION_CONFIRMED','no'),('MCU_TEST_AUTHORIZATION',''),
                 ('MCU_TEST_AUTHORIZATION','pending'),('MCU_TEST_MANIFEST_SHA256',''),('MCU_TEST_TARGET_SHA256','wrong'),
                 ('MCU_TEST_BROWSER_MANIFEST_SHA256',''),('MCU_TEST_CACHE_SHA256',''),('PATH','/tmp:/usr/bin'),
                 ('HTTP_PROXY','http://example.invalid'),('GITHUB_TOKEN','synthetic'),('SSH_AUTH_SOCK','/tmp/socket'),
                 ('PLAYWRIGHT_NODEJS_PATH','/tmp/node'),('MOZ_DISABLE_CONTENT_SANDBOX','1'),('PYTHONOPTIMIZE','1')]
        for key, value in cases:
            with self.subTest(key=key), self.assertRaises(RuntimeError):
                guard.check_policy(GOOD_FACTS,{**GOOD_ENV,key:value})

    def test_reject_actual_preflight_before_package_lookup(self):
        with patch.object(guard,'host_facts',return_value={**GOOD_FACTS,'uid':0}), patch.object(guard.metadata,'version') as version:
            with self.assertRaises(RuntimeError):guard.preflight('/unused')
            version.assert_not_called()

    def test_launch_options(self):
        self.assertEqual(guard.launch_options('chromium'),{'headless':True,'chromium_sandbox':True})
        self.assertEqual(guard.launch_options('firefox'),{'headless':True})
        for engine, executable in [('chromium','/usr/bin/chromium'),('firefox','/usr/bin/firefox'),('webkit',None)]:
            with self.subTest(engine=engine),self.assertRaises(RuntimeError):guard.launch_options(engine,executable)
        with self.assertRaises(RuntimeError):guard.preflight('/unused','/usr/bin/chromium')

    def test_exact_manifest_and_rejection(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); f=root/'public.txt'; f.write_bytes(b'approved')
            manifest=root/'SHA256SUMS.txt'; manifest.write_text(guard.file_sha(f)+'  public.txt\n')
            digest=guard.file_sha(manifest)
            self.assertEqual(guard.verify_repository(root,digest),1)
            with self.assertRaises(RuntimeError):guard.verify_repository(root,DIGEST)
            f.write_bytes(b'changed')
            with self.assertRaises(RuntimeError):guard.verify_repository(root,digest)
            f.write_bytes(b'approved'); extra=root/'extra.txt';extra.write_text('synthetic')
            with self.assertRaises(RuntimeError):guard.verify_repository(root,digest)
            extra.unlink(); (root/'alias').symlink_to(f)
            with self.assertRaises(RuntimeError):guard.verify_repository(root,digest)
            (root/'alias').unlink();manifest.write_text(guard.file_sha(f)+'  ../public.txt\n')
            with self.assertRaises(RuntimeError):guard.verify_repository(root,guard.file_sha(manifest))

    def test_target_requires_independent_hash(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); rel=root/'docs/releases';rel.mkdir(parents=True)
            target=rel/'target.xlsx';target.write_bytes(b'synthetic-not-a-real-workbook')
            dist=rel/'dist.zip';dist.write_bytes(b'synthetic-distribution')
            m={'version':'3.3.0','file':target.name,'sha256':guard.file_sha(target),'distribution':{'file':dist.name,'sha256':guard.file_sha(dist)}}
            (rel/'latest.json').write_text(json.dumps(m)); self.assertEqual(guard.release_target(root,m['sha256'])[1],target)
            with self.assertRaises(RuntimeError):guard.release_target(root,DIGEST)
            dist.write_bytes(b'changed')
            with self.assertRaises(RuntimeError):guard.release_target(root,m['sha256'])

    def test_browser_metadata_rejection(self):
        m={'browsers':[{'name':name,'revision':rev,'browserVersion':v} for name,(rev,v) in guard.EXPECTED_BROWSERS.items()]}
        guard.check_browser_metadata(m,'1.66.1')
        with self.assertRaises(RuntimeError):guard.check_browser_metadata(m,'1.66.2')
        bad=copy.deepcopy(m);bad['browsers'][2]['revision']='1578'
        with self.assertRaises(RuntimeError):guard.check_browser_metadata(bad,'1.66.1')
        bad=copy.deepcopy(m);bad['browsers'][0]['revisionOverrides']={'ubuntu24.04-x64':'0000'}
        with self.assertRaises(RuntimeError):guard.check_browser_metadata(bad,'1.66.1')

    def test_browser_cache_rejection(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            for name in ('chromium-1260','chromium_headless_shell-1260','firefox-1589'):
                (root/name).mkdir();(root/name/'dummy').write_text(name)
            before=guard.cache_inventory(root)['sha256'];(root/'firefox-1589/dummy').write_text('changed')
            self.assertNotEqual(before,guard.cache_inventory(root)['sha256'])
            (root/'firefox-1589/escape').symlink_to('/etc/passwd')
            with self.assertRaises(RuntimeError):guard.cache_inventory(root)
            (root/'firefox-1589/escape').unlink();(root/'firefox-1589/dummy').unlink()
            with self.assertRaises(RuntimeError):guard.cache_inventory(root)

    def test_renderer_evidence(self):
        cache=Path('/tmp/synthetic-sec01d-cache'); exe=str(cache/'chromium-1260/chrome')
        base={'pid':123,'args':[exe,'--type=renderer'],'Seccomp':'2','NoNewPrivs':'1','Seccomp_filters':'2'}
        result=guard.check_chromium_processes([base],cache,1);self.assertEqual(result['renderer_processes'],1)
        for bad in ([],[{**base,'args':[exe,'--type=renderer','--no-sandbox']}],
                    [{**base,'Seccomp':'0'}],[{**base,'NoNewPrivs':'0'}],
                    [{**base,'Seccomp_filters':'1'}],[{**base,'Seccomp_filters':None}],
                    [{**base,'args':[exe]}],[base,{**base,'args':['/tmp/unapproved/chrome','--type=renderer']}],
                    [{**base,'args':['/tmp/unapproved/chrome','--type=renderer']} ]):
            with self.subTest(bad=bad),self.assertRaises(RuntimeError):guard.check_chromium_processes(bad,cache,1)

    def test_real_chromium_command_line_format(self):
        # Chromium child processes report one space-separated string, not separate arguments.
        with tempfile.TemporaryDirectory() as d:
            proc=Path(d)/'77';proc.mkdir();(proc/'status').write_text(f'PPid:\t{guard.os.getpid()}\nSeccomp:\t2\nNoNewPrivs:\t1\nSeccomp_filters:\t1\n')
            (proc/'cmdline').write_bytes(b'/cache/chromium_headless_shell-1260/shell --type=renderer --headless\0')
            with patch.object(guard,'Path',side_effect=lambda p:Path(d) if p=='/proc' else Path(p)):rows=guard.descendant_processes()
            self.assertEqual(guard.check_chromium_processes(rows,'/cache',0)['renderer_processes'],1)
            (proc/'cmdline').write_bytes(b'/cache/chromium_headless_shell-1260/shell --type=renderer --no-sandbox\0')
            with patch.object(guard,'Path',side_effect=lambda p:Path(d) if p=='/proc' else Path(p)):rows=guard.descendant_processes()
            with self.assertRaises(RuntimeError):guard.check_chromium_processes(rows,'/cache',0)

    def test_firefox_content_evidence(self):
        exe='/cache/firefox-1589/firefox/firefox'
        parent={'pid':1,'args':[exe,'-headless'],'Seccomp':'0','NoNewPrivs':'1','Seccomp_filters':'0'}
        tab={'pid':2,'args':[exe,'-contentproc','3','tab'],'Seccomp':'2','NoNewPrivs':'1','Seccomp_filters':'1'}
        self.assertEqual(guard.check_firefox_processes([parent,tab],'/cache',0)['content_processes'],1)
        for bad in ([],[parent],[parent,{**tab,'Seccomp':'0'}],[parent,{**tab,'NoNewPrivs':'0'}],[parent,{**tab,'Seccomp_filters':'0'}],
                    [parent,tab,{**tab,'Seccomp':'0'}],[{**tab,'args':['/usr/bin/firefox','-contentproc','3','tab']}]):
            with self.subTest(bad=bad),self.assertRaises(RuntimeError):guard.check_firefox_processes(bad,'/cache',0)

    def test_firefox_policy_only_adds_one_certificate(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d).resolve();ca=root/'ca.crt';ca.write_text('synthetic');policy=root/'firefox_policies.json';me=guard.os.getuid()
            good={'policies':{'Certificates':{'Install':[str(ca)]}}}
            def check(data,access=False,owner=me):
                policy.write_text(json.dumps(data))
                with patch.object(guard.os,'access',return_value=access):guard.check_firefox_policy(policy,owner)
            check(good)
            for bad in ({},{'policies':{}},{'policies':{'Certificates':{'Install':[]}}},{'policies':{'Certificates':{'Install':[str(ca),str(ca)]}}},
                        {'policies':{**good['policies'],'Proxy':{'Mode':'manual'}}},{'policies':{'Certificates':{'Install':['/etc/ssl/other.crt']}}},
                        {'policies':{'Certificates':{'Install':[str(ca)],'ImportEnterpriseRoots':True}}}):
                with self.subTest(bad=bad),self.assertRaises(RuntimeError):check(bad)
            with self.assertRaises(RuntimeError):check(good,access=True)
            with self.assertRaises(RuntimeError):check(good,owner=me+1)

if __name__ == '__main__': unittest.main(verbosity=2)
