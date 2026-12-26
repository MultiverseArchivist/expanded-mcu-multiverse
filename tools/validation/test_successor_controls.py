"""Actual pure and filesystem controls, no sockets/keys/certificates/browser."""
import copy
import datetime as dt
import hashlib
import json
import shutil
import tempfile
import sys
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch
import qualification_https as tls
import successor_gate as gate
from validate import public_gate, ROOT
sys.path.insert(0,str(ROOT/'docs/offline'))
import migrate_progress as migrate

class GateTests(unittest.TestCase):
    def test_duplicate_json(self):
        for b in (b'{"a":1,"a":2}',b'{"x":{"a":1,"a":2}}',b'{"x":NaN}'):
            with self.subTest(b=b),self.assertRaises(ValueError):gate.strict_json(b)
    def test_existing_gate_hold(self):
        with self.assertRaisesRegex(ValueError,'Development-only profile|manifest fingerprint required|unapproved'):public_gate(ROOT)
    def test_proposal_not_approval(self):
        with self.assertRaisesRegex(ValueError,'unapproved'):gate.verify_controls(ROOT,{'activation':'PROPOSED'},'a'*64)
    def test_independent_pin_required(self):
        for value in (None,'','bad','A'*64):
            with self.subTest(value=value),self.assertRaisesRegex(ValueError,'fingerprint required'):gate.verify_controls(ROOT,{'activation':'APPROVED'},value)
    def test_different_manifest(self):
        with self.assertRaisesRegex(ValueError,'Unapproved manifest'):gate.verify_controls(ROOT,{'activation':'APPROVED'},'a'*64)
    def test_exact_transitions(self):
        old={'A':('A',1,{}),'B':('B',2,{})};new={**old,'A':('B',3,{})}
        valid=[{'id':'A','from':'A','to':'B'}]
        gate.verify_transitions(old,new,valid)
        for bad in ([],valid*2,[{'id':'B','from':'B','to':'A'}],valid+[{'id':'B','from':'B','to':'A'}]):
            with self.subTest(bad=bad),self.assertRaises(ValueError):gate.verify_transitions(old,new,bad)
        with self.assertRaisesRegex(ValueError,'lost'):gate.verify_transitions(old,{'A':new['A']},valid)
    def test_historical_role_exact(self):
        index={'A':('Main',2,{'status':'Not Started','rating':''}),'B':('Doc',2,{'status':'','rating':''})}
        roles={'A':'regular','B':'aggregate marker'};sheets={'Main':'main','Doc':'documentary'}
        blank={'B':{'sheet':'Doc','role':'aggregate marker'}}
        gate.clean_progress(index,roles,sheets,blank)
        for changed in ('Completed','Not Started','1'):
            bad=copy.deepcopy(index);bad['B'][2]['status']=changed
            with self.subTest(changed=changed),self.assertRaises(ValueError):gate.clean_progress(bad,roles,sheets,blank)
        with self.assertRaises(ValueError):gate.clean_progress(index,roles,sheets,{})
        with self.assertRaises(ValueError):gate.clean_progress(index,{**roles,'B':'excluded unitemized unit'},sheets,blank)
    def test_signed_binding(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);rel=root/'docs/releases';rel.mkdir(parents=True)
            (rel/'a.xlsx').write_bytes(b'test');(rel/'b.zip').write_bytes(b'zip')
            a={'file':'a.xlsx','sha256':gate.sha(b'test'),'size':4}
            z={'file':'b.zip','sha256':gate.sha(b'zip'),'size':3}
            signed={**a,'distribution':z,'sequence':8,'version':'3.2.0','releaseDate':'2026-12-18','inventory':{},'compatibility':{},'releaseNotes':'v3.2.0.md'}
            unsigned={k:v for k,v in signed.items() if k not in ('sequence','size')}; unsigned['distribution']={k:z[k] for k in ('file','sha256')}
            prof={'alignment_target':a,'signed_metadata':{'sequence':8}}
            gate.check_binding(root,prof,unsigned,signed)
            for change in ({'sequence':7},{'size':5},{'inventory':{'main':1}},{'file':'../a.xlsx'}):
                with self.subTest(change=change),self.assertRaises(ValueError):gate.check_binding(root,prof,unsigned,{**signed,**change})
            (rel/'b.zip').write_bytes(b'bad')
            with self.assertRaisesRegex(ValueError,'size/digest'):gate.check_binding(root,prof,unsigned,signed)
    def test_deferral_must_be_explicit(self):
        self.assertTrue(gate.deferred({'deferred':'Owner decision 24 DEC 2026'}))
        for pin in (None,{},{'deferred':''},{'deferred':True},{'deferred':'x'},{'deferred':'Owner decision','sequence':1},'deferred'):
            with self.subTest(pin=pin):self.assertFalse(gate.deferred(pin))
    def test_deferred_signing_requires_matching_updaters(self):
        unsigned=gate.strict_json((ROOT/'docs/releases/latest.json').read_bytes())
        target={'file':unsigned['file'],'sha256':unsigned['sha256'],'size':(ROOT/'docs/releases'/unsigned['file']).stat().st_size}
        prof={'alignment_target':target,'signed_metadata':{'deferred':'Owner decision 24 DEC 2026'}}
        names=('docs/assets/update.js','docs/assets/release-verifier.js','docs/offline/migrate_progress.py')
        other='0'*64
        cases=[(None,None,None),
            ('docs/assets/update.js',(target['sha256'],other),'differs from the approved'),
            ('docs/assets/update.js',('size: %d'%target['size'],'size: 1'),'differs from the approved'),
            ('docs/offline/migrate_progress.py',(target['sha256'],other),'differs from the approved'),
            ('docs/offline/migrate_progress.py',('OFFICIAL_TARGET_SHA256 = ','PIN = '),'missing or ambiguous'),
            ('docs/assets/release-verifier.js',('status: "unconfigured"','status: "configured"'),'Production trust configured')]
        for name,change,reason in cases:
            with self.subTest(name=name,reason=reason),tempfile.TemporaryDirectory() as d:
                root=Path(d);(root/'docs/releases').mkdir(parents=True)
                for n in names:
                    (root/n).parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(ROOT/n,root/n)
                if name:
                    text=(root/name).read_text(encoding='utf-8');self.assertIn(change[0],text);(root/name).write_text(text.replace(*change),encoding='utf-8')
                    with self.assertRaisesRegex(ValueError,reason):gate.signed_metadata(root,prof,unsigned)
                else:
                    gate.signed_metadata(root,prof,unsigned)
                    with self.assertRaisesRegex(ValueError,'Manifest differs'):gate.signed_metadata(root,prof,{**unsigned,'sha256':other})
                    (root/'docs/releases/latest.signed.json').write_text('{}')
                    with self.assertRaisesRegex(ValueError,'envelope present'):gate.signed_metadata(root,prof,unsigned)
    def test_signed_gate_no_envelope(self):
        with self.assertRaisesRegex(ValueError,'Missing or unapproved'):gate.signed_metadata(ROOT,{'signed_metadata':{'envelope_sha256':'a'*64}}, {})

class TLSTests(unittest.TestCase):
    def test_origin_policy(self):
        base='https://127.0.0.1:1234/'
        self.assertTrue(tls.origin_allowed(base,base+'a?x=1','GET',None))
        self.assertTrue(tls.origin_allowed(base,base,'HEAD',None))
        for url,method,body in [('http://127.0.0.1:1234/','GET',None),('https://127.0.0.1:12345/','GET',None),('https://localhost:1234/','GET',None),('https://127.0.0.1:1234@evil.invalid/','GET',None),(base,'POST',None),(base,'GET',''),('https://[::1]:1234/','GET',None),('https://[bad','GET',None)]:
            with self.subTest(url=url,method=method):self.assertFalse(tls.origin_allowed(base,url,method,body))
    def test_receipt_file_contract(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); files={}
            for name in ('ca','leaf','key'):
                data=('SYNTHETIC-NOT-CRYPTO-'+name).encode(); (root/name).write_bytes(data);files[name]={'name':name,'sha256':gate.sha(data)}
            rec={'schema':1,'authorization':'AUTH-EXAMPLE','engine':'chromium','repo_manifest_sha256':'b'*64,'scenario':'trusted','expires_utc':'2027-01-01T00:00:00Z','files':files,'trust_evidence_sha256':'c'*64,'browser_profile_evidence_sha256':'d'*64}
            now=dt.datetime(2026,12,21,tzinfo=dt.timezone.utc)
            def check(r=rec,clock=now):
                return tls.validate_receipt(root,r,'a'*64,'AUTH-EXAMPLE','chromium','b'*64,'trusted',clock)
            # Read-only access is modeled here, file resolution and hashes are actual.
            with patch.object(tls.os,'access',return_value=False):
                self.assertEqual(set(check()),{'ca','leaf','key'})
                for key,value in [('schema',True),('engine','firefox'),('scenario','wrong-san'),('authorization','OTHER'),('repo_manifest_sha256','x'),('trust_evidence_sha256',''),('browser_profile_evidence_sha256','')]:
                    with self.subTest(key=key),self.assertRaises(ValueError):check({**rec,key:value})
                with self.assertRaises(ValueError):check(clock=dt.datetime(2027,1,1,tzinfo=dt.timezone.utc))
                bad=copy.deepcopy(rec);bad['files']['leaf']['name']='../leaf'
                with self.assertRaises(ValueError):check(bad)
                (root/'key').write_bytes(b'changed')
                with self.assertRaisesRegex(ValueError,'fingerprint mismatch'):check()
                (root/'key').unlink();(root/'key').symlink_to(root/'ca')
                with self.assertRaises(ValueError):check()
            with patch.object(tls.os,'access',return_value=True),self.assertRaises(ValueError):tls.fixed_file(root/'leaf',root)
    def test_guarded_request_targets(self):
        from email.message import Message
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);(root/'index.html').write_text('synthetic')
            (root/'dir').mkdir();(root/'alias').symlink_to(root/'index.html')
            def check(path,host='127.0.0.1:1234',length=None,transfer=None):
                errors=[];calls=[];headers=Message();headers['Host']=host
                if length is not None:headers['Content-Length']=length
                if transfer:headers['Transfer-Encoding']=transfer
                fake=SimpleNamespace(headers=headers,server=SimpleNamespace(server_port=1234),path=path,directory=d,send_error=errors.append)
                tls.BoundHandler._guarded(fake,lambda:calls.append(1))
                return calls,errors
            self.assertEqual(check('/index.html?v=1'),([1],[]))
            self.assertEqual(check('/'),([1],[]))
            for path in ('/../index.html','/%2e%2e/index.html','//other/index.html','/alias','/dir','/missing','http://example.invalid/index.html'):
                with self.subTest(path=path):self.assertEqual(check(path),([],[403]))
            self.assertEqual(check('/index.html','localhost:1234'),([],[403]))
            self.assertEqual(check('/index.html',length='1'),([],[403]))
            self.assertEqual(check('/index.html',transfer='chunked'),([],[403]))
    def test_no_tls_fallback_on_load_failure(self):
        with patch.object(tls,'load_receipt',return_value=({}, {'leaf':Path('/no-leaf'),'key':Path('/no-key')})),patch.object(tls,'TLSLoopbackServer') as listener:
            with self.assertRaises(OSError):
                with tls.https_server(ROOT/'docs',Path('/none'),'a'*64,{},'chromium'): self.fail('yielded')
            listener.assert_not_called()

class ExcelPartTests(unittest.TestCase):
    """Parts Excel adds after printing, notes or labels: allowed in the user's workbook only, exact type and owner."""
    SHEET='xl/worksheets/sheet3.xml'; OWNERS={'worksheet':SHEET,'workbook':'xl/workbook.xml',None:''}
    PARTS=dict(zip(('xl/printerSettings/printerSettings1.bin','xl/comments1.xml','xl/drawings/vmlDrawing1.vml','xl/threadedComments/threadedComment1.xml','xl/persons/person.xml','docMetadata/LabelInfo.xml'),migrate.UNREAD_PARTS))
    def screen(self,part,relation=None,owner=None,content=None,own=True,body=b'not XML, never parsed',anchor_in=None):
        _,kind,typ,ct=self.PARTS[part]; owner=self.OWNERS[kind] if owner is None else owner
        folder,_,base=owner.rpartition('/'); rels=(folder+'/' if folder else '')+'_rels/'+base+'.rels'
        item='<Relationship xmlns="%s" Id="synthetic" Type="%s" Target="/%s"/>'%(migrate.PACKAGE_REL,relation or typ,part)
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'old.xlsx'
            with zipfile.ZipFile(next((ROOT/'docs/releases').glob('*_v3.1.0_*.xlsx'))) as z: data={n:z.read(n) for n in z.namelist()}
            def insert(name,text):
                head,_,tail=data[name].rpartition(b'</'); data[name]=head+text.encode()+b'</'+tail
            if rels in data: insert(rels,item)
            else: data[rels]=('<Relationships xmlns="%s">%s</Relationships>'%(migrate.PACKAGE_REL,item)).encode()
            insert('[Content_Types].xml','<Override xmlns="http://schemas.openxmlformats.org/package/2006/content-types" PartName="/%s" ContentType="%s"/>'%(part,content or ct))
            if anchor_in: insert(anchor_in,'<legacyDrawing xmlns="%s"/>'%migrate.NS)
            data[part]=body
            with zipfile.ZipFile(path,'w',zipfile.ZIP_DEFLATED) as z:
                for n,b in data.items(): z.writestr(n,b)
            with migrate.Workbook(path,own=own) as w: return part in w.docs
    def test_accepted_but_never_read(self):
        for part in self.PARTS:
            with self.subTest(part=part): self.assertFalse(self.screen(part))
        self.assertFalse(self.screen('xl/drawings/vmlDrawing1.vml',anchor_in=self.SHEET))
    def test_target_stays_strict(self):
        for part in self.PARTS:
            with self.subTest(part=part),self.assertRaisesRegex(ValueError,'archive member'): self.screen(part,own=False)
    def test_exact_relationship_and_owner(self):
        for part,(_,kind,typ,_ct) in self.PARTS.items():
            for bad in ('https://example.invalid/'+typ.rsplit('/',1)[-1],migrate.REL_PREFIX+'oleObject',migrate.REL_PREFIX+'image'):
                with self.subTest(part=part,bad=bad),self.assertRaisesRegex(ValueError,'relationship'): self.screen(part,relation=bad)
            for other,owner in self.OWNERS.items():
                if other != kind:
                    with self.subTest(part=part,owner=owner),self.assertRaisesRegex(ValueError,'relationship'): self.screen(part,owner=owner)
    def test_content_type_and_anchor_location(self):
        for part in self.PARTS:
            with self.subTest(part=part),self.assertRaisesRegex(ValueError,'content type'): self.screen(part,content='application/vnd.ms-office.vbaProject')
        with self.assertRaisesRegex(ValueError,'active workbook content'): self.screen('xl/comments1.xml',anchor_in='xl/workbook.xml')

if __name__=='__main__':unittest.main(verbosity=2)
