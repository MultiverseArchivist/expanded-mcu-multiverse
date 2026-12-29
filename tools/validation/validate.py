#!/usr/bin/env python3
"""Shared BL-016 / GH-008 public release gate (Python 3.10+, standard library)."""
import argparse, collections, datetime, hashlib, io, json, posixpath, re, subprocess, sys
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit, unquote
from html.parser import HTMLParser
from zipfile import ZipFile
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
PROFILE = json.loads((HERE / 'profile.json').read_text(encoding='utf-8'))
N = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
R = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'

def require(condition, msg):
    if not condition: raise ValueError(msg)

def sha(b): return hashlib.sha256(b).hexdigest()
def norm(s): return ' '.join(str(s or '').casefold().split())
def xml(data):
    require(not re.search(br'<!\s*(DOCTYPE|ENTITY)', data, re.I), 'Unsupported XML declaration')
    return ET.fromstring(data)

def safe_name(name):
    p = PurePosixPath(name)
    require(not p.is_absolute() and not any(x in ('..', '.') for x in p.parts) and '\\' not in name and ':' not in name and not any(ord(c)<32 for c in name), 'Unsafe archive or manifest path')
    return p.as_posix()

def archive(data):
    z = ZipFile(io.BytesIO(data)); names = [i.filename for i in z.infolist()]
    require(len(names) <= 1000 and len(set(n.casefold() for n in names)) == len(names), 'Archive member count or duplicate names')
    require(sum(i.file_size for i in z.infolist()) <= 80_000_000 and all(i.file_size <= 40_000_000 and not (i.flag_bits & 1) and (i.external_attr >> 16 & 0o170000) != 0o120000 for i in z.infolist()), 'Archive size, encryption or symlink policy')
    for n in names: safe_name(n)
    require(z.testzip() is None, 'Archive CRC failure')
    return z

def verify_manifest(data, contents):
    seen=set()
    for line in data.decode('utf-8-sig').splitlines():
        if not line.strip(): continue
        m=re.fullmatch(r'([0-9a-fA-F]{64})\s+\*?(.+)', line)
        require(m is not None, 'Malformed checksum line')
        name=safe_name(m[2].removeprefix('./'))
        require(name not in seen and name in contents, 'Duplicate or missing checksummed file')
        require(sha(contents[name]) == m[1].lower(), 'Checksum mismatch: '+name)
        seen.add(name)
    require(seen == set(contents), 'Checksum manifest does not cover exact file set')
    return len(seen)

class Workbook:
    def __init__(self, data, approved, profile=None):
        profile = PROFILE if profile is None else profile
        self.profile=profile; self.roles={}
        self.z=archive(data); self.parts={n: self.z.read(n) for n in self.z.namelist()}; self.trees={n:xml(b) for n,b in self.parts.items() if n.endswith(('.xml','.rels'))}
        require(set(self.parts)==set(approved['parts']), 'Unapproved workbook package parts')
        for name,t in self.trees.items():
            if name.endswith('.rels'):
                base=posixpath.dirname(posixpath.dirname(name))
                for r in t:
                    target=r.get('Target',''); require(r.get('TargetMode')!='External', 'External workbook relationship')
                    resolved=target.lstrip('/') if target.startswith('/') else posixpath.normpath(posixpath.join(base,target))
                    require(resolved in self.parts, 'Broken workbook relationship')
        w=self.trees['xl/workbook.xml']; self.w=w
        rels={r.get('Id'):r.get('Target') for r in self.trees['xl/_rels/workbook.xml.rels']}
        self.sheets={s.get('name'):(rels[s.get(R+'id')].lstrip('/') if rels[s.get(R+'id')].startswith('/') else posixpath.normpath(posixpath.join('xl',rels[s.get(R+'id')]))) for s in w.find(N+'sheets')}
        require({s.get('name'):s.get('state','visible') for s in w.find(N+'sheets')}==approved['sheets'], 'Unapproved workbook sheet or visibility')
        self.shared=[''.join(t.text or '' for t in si.iter(N+'t')) for si in self.trees.get('xl/sharedStrings.xml',[])]
        self.rows={}; self.fields={}; self.index={}; self.formulas=[]; self.caches=0; self.errors=0
        for part in sorted(self.parts):
            if not part.startswith('xl/worksheets/'): continue
            seen=set()
            for c in self.trees[part].iter(N+'c'):
                addr=c.get('r'); require(addr and re.fullmatch('[A-Z]+[1-9][0-9]*',addr) and addr not in seen, 'Invalid/duplicate cell address'); seen.add(addr)
                f=c.find(N+'f'); v=c.find(N+'v')
                if f is not None:
                    require('#REF!' not in (f.text or ''), 'Broken formula reference')
                    self.formulas.append([part,addr,f.text or '',sorted(f.attrib.items())]); self.caches+=bool(v is not None and v.text)
                self.errors+=c.get('t')=='e'
        require(self.errors==0,'Explicit workbook error cells')
        require(len(self.formulas)==approved['formula_count'] and sha(json.dumps(self.formulas,ensure_ascii=False,separators=(',',':')).encode())==approved['formula_digest'],'Unapproved formula change')
        for sheet,category in profile['inventory_sheets'].items():
            t=self.trees[self.sheets[sheet]]; rows={}
            for row in t.find(N+'sheetData').findall(N+'row'):
                num=int(row.get('r')); require(num not in rows,'Duplicate row'); rows[num]={re.match('[A-Z]+',c.get('r'))[0]:c for c in row.findall(N+'c')}
            self.rows[sheet]=rows
            labels={col:norm(self.value(c)) for col,c in rows[1].items()}
            def resolve(aliases,required=False):
                cols=[c for c,h in labels.items() if h in aliases]; require(len(cols)<=1 and (not required or len(cols)==1),'Missing or ambiguous schema field: '+sheet); return cols[0] if cols else None
            fields={f:resolve(a,category!='future' and f in ('status','rating','completed_on')) for f,a in profile['personal_headers'].items()}
            role_col=resolve(['asset role'])
            fields.update(id=resolve(profile['id_headers'],True),title=resolve(profile['title_headers'],True),runtime=resolve(['minutes (est.)','minutes (estimated)']))
            self.fields[sheet]=fields
            for row,cells in rows.items():
                if row==1: continue
                pid=self.value(cells.get(fields['id'])); title=self.value(cells.get(fields['title']))
                personal={f:self.value(cells.get(col)) for f,col in fields.items() if f in profile['personal_headers'] and col}
                if not pid and not title:
                    require(all(not v or (f=='status' and norm(v)=='not started') for f,v in personal.items()),'Progress on unidentified row'); continue
                require(bool(title) and bool(re.fullmatch('[A-Z][A-Z0-9]*-[0-9]+',pid)) and pid not in self.index,'Missing/duplicate/invalid permanent ID or title')
                self.index[pid]=(sheet,row,personal)
                self.roles[pid]=norm(self.value(cells.get(role_col))) if role_col else None
    def value(self,c):
        if c is None:return ''
        f=c.find(N+'f'); v=c.findtext(N+'v','')
        if f is not None:return '='+str(f.text or '')
        if c.get('t')=='s':return self.shared[int(v)]
        if c.get('t')=='inlineStr':return ''.join(t.text or '' for t in c.iter(N+'t'))
        return v
    def count(self):return dict(collections.Counter(self.profile['inventory_sheets'][s] for s,_,_ in self.index.values()))
    def clean(self, blank_roles=None):
        from successor_gate import clean_progress
        clean_progress(self.index, self.roles, self.profile['inventory_sheets'], blank_roles or {})
        require(all(not x.strip() for x in self.shared),'Unapproved shared-string payload (review new schema)')
    def calc(self, force='1'):
        props=self.w.find(N+'calcPr'); require(props is not None and all(props.get(k)==v for k,v in {'calcMode':'auto','fullCalcOnLoad':'1','forceFullCalc':force}.items()),'Calculation settings')
        return {'formula_count':len(self.formulas),'populated_formula_caches':self.caches,'chart_parts':sum(n.startswith('xl/charts/') for n in self.parts),'calc_chain': 'xl/calcChain.xml' in self.parts,'dynamic_array_metadata': 'xl/metadata1.xml' in self.parts}

class Links(HTMLParser):
    def __init__(self,path):
        super().__init__(); self.urls=[]; self.ids=set(); self.feed(path.read_text(encoding='utf-8'))
    def handle_starttag(self,tag,attrs):
        a=dict(attrs); self.ids.update([a['id']] if 'id' in a else []); self.urls.extend(a[k] for k in ('href','src','action') if a.get(k))

def check_links(root):
    docs=root/'docs'; pages={p.resolve():Links(p) for p in docs.rglob('*.html')}; count=0
    for p,parser in pages.items():
        for url in parser.urls:
            u=urlsplit(url)
            if u.scheme or u.netloc: continue
            q=(p.parent/unquote(u.path)).resolve() if u.path else p
            if q.is_dir():q=q/'index.html'
            require(q.is_relative_to(docs.resolve()) and q.is_file(),'Broken internal website path: '+p.name+' '+url)
            if u.fragment and q.suffix=='.html':require(unquote(u.fragment) in pages[q].ids,'Broken anchor: '+p.name+' '+url)
            count+=1
    return count

def public_gate(root, development=False, approved_manifest=None):
    from successor_gate import strict_json, verify_controls, release_signature, verify_transitions
    profile = strict_json((root/'tools/validation/profile.json').read_bytes())
    successor = profile.get('profile_version') == 2
    if successor:
        require(not development, 'Successor publication controls require strict mode; no staged bypass')
        verify_controls(root, profile, approved_manifest)
    else:
        require(profile == PROFILE and profile.get('profile_version') == 1, 'Unexpected legacy profile')
    # Fail closed on unreviewed payloads, including hidden files outside docs.
    require(development or not profile.get('development_only_offline_divergence'), 'Development-only profile: integrate approved matching release assets before publication')
    paths={p.relative_to(root).as_posix():p for p in root.rglob('*') if p.is_file() and p.relative_to(root).parts[0] != '.git'}
    require(not any(p.is_symlink() or not (p.is_file() or p.is_dir()) for p in root.rglob('*') if p.relative_to(root).parts[0] != '.git'),'Symlink or special file in candidate')
    entries=strict_json((root/'tools/validation/allowed_paths.json').read_bytes())
    require(type(entries) is list and all(type(x) is str and safe_name(x)==x for x in entries) and len(entries)==len(set(entries)), 'Malformed or duplicate allowlist entry')
    allowed=set(entries)
    require(set(paths)==allowed,'Unapproved/missing repository paths: '+str(len(set(paths)^allowed)))
    require(all(not re.search(r'(?i)(personal[_ -]?master|validation[_ -]?report|acceptance[_ -]?kit|private[_ -]?research|marathon[_ -]?log)',n) for n in paths),'Prohibited publication filename')
    contents={n:p.read_bytes() for n,p in paths.items() if n!='SHA256SUMS.txt'}
    count=verify_manifest(paths['SHA256SUMS.txt'].read_bytes(),contents)
    for n,h in profile['vendor'].items():require(sha(contents[n])==h,'Vendor fingerprint mismatch')
    rel=root/'docs/releases'; m=strict_json((rel/'latest.json').read_bytes()); version=m['version']
    if successor: release_signature(root, profile, m)
    require(version==profile['approved_release'],'Release profile not approved')
    require(datetime.date.fromisoformat(m['releaseDate']).isoformat()==m['releaseDate'],'Release date')
    require(m['inventory']==profile['approved_inventory'][version],'Manifest inventory')
    require(m['releaseNotes']=='v'+version+'.md' and (rel/m['releaseNotes']).is_file(),'Release notes reference')
    require(all(isinstance(m['compatibility'][k],str) and m['compatibility'][k].strip() for k in ('format','tested','excel')),'Compatibility text missing')
    books={}; inv={}; calc={}
    for name,approved in profile['approved_workbooks'].items():
        data=(rel/name).read_bytes();
        if successor: require(sha(data)==approved['sha256'],'Workbook not approved by byte hash')
        w=Workbook(data,approved,profile); w.clean(approved.get('blank_historical_roles')); calc[name]=w.calc(approved.get('force_full_calc','1')); require(sha(data)==approved['sha256'],'Workbook not approved by byte hash'); books[name]=data; inv[name]=w
    for name,approved in profile['approved_distributions'].items():
        data=(rel/name).read_bytes(); z=archive(data); require(set(z.namelist())==set(approved['members']),'Unapproved distribution contents'); verify_manifest(z.read('SHA256SUMS.txt'),{n:z.read(n) for n in z.namelist() if n not in ('SHA256SUMS.txt','SHA256SUMS.sig.json')})
        nested=[n for n in z.namelist() if n.endswith('.xlsx')]; require(len(nested)==1 and nested[0] in books and z.read(nested[0])==books[nested[0]],'Embedded workbook differs from website')
        require(sha(data)==approved['sha256'],'Unapproved distribution byte hash')
        if name==m['distribution']['file']:
            for a,b in [('RELEASE_NOTES.md',m['releaseNotes']),('UPGRADE.md','../offline/UPGRADE.md'),('migrate_progress.py','../offline/migrate_progress.py')]+([('LICENSING.md','../../LICENSING.md'),('licenses/CC-BY-NC-SA-4.0.txt','../licenses/CC-BY-NC-SA-4.0.txt'),('licenses/MIT.txt','../licenses/MIT.txt')] if successor else []):
                staged = profile.get('development_only_offline_divergence',{}).get(a) if development else None
                if staged:
                    require(a in ('UPGRADE.md','migrate_progress.py') and staged == {'archived_sha256':sha(z.read(a)), 'development_sha256':sha((rel/b).read_bytes())}, 'Unapproved staged offline asset divergence: '+a)
                else: require(z.read(a)==(rel/b).read_bytes(),'Latest distribution/website asset mismatch: '+a)
    require(m['file'] in books and sha(books[m['file']])==m['sha256'],'Manifest workbook checksum')
    if successor:
        require(set(profile['exact_transitions'])==set(profile['approved_inventory']) and all(v in profile['approved_inventory'] for v in ('3.0.0','3.1.0','3.2.0','3.3.0')), 'Incomplete transition approval population')
    require(m['distribution']['file'] in profile['approved_distributions'] and sha((rel/m['distribution']['file']).read_bytes())==m['distribution']['sha256'],'Manifest distribution checksum')
    current=inv[m['file']]; require(current.count()==m['inventory'],'Actual inventory mismatch')
    for name,w in inv.items():
        v=re.search(r'_v(\d+\.\d+\.\d+)_',name)[1]; require(w.count()==profile['approved_inventory'][v],'Historical inventory mismatch')
        require(set(w.index)<=set(current.index),'Previously published ID lost; require approved retirement policy')
        if successor: verify_transitions(w.index,current.index,profile['exact_transitions'].get(v,[]))
        else: require(all(current.index[i][0]==w.index[i][0] for i in w.index),'Unapproved cross-sheet ID change')
    links=check_links(root)
    if successor:
        require(set(profile['approved_public_text_and_code']) == set(contents)-{'tools/validation/profile.json','tools/validation/allowed_paths.json'}-{'docs/releases/'+n for n in (*books,*profile['approved_distributions'])}, 'Incomplete successor public pin population')
    for name,digest in profile['approved_public_text_and_code'].items():
        require(sha(contents[name])==digest,'Unapproved public text/code bytes: '+name)
    subprocess.run([sys.executable,str(root/'tools/fingerprint_assets.py'),'--check'],check=True)
    return {'checksummed_files':count,'internal_links':links,'inventory':current.count(),'workbook_calculation':calc,'approved_workbooks':len(books),'approved_distributions':len(profile['approved_distributions'])}

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--root',type=Path,default=ROOT); p.add_argument('--development',action='store_true',help='Explicit staged checks only; never a publication pass'); p.add_argument('--approved-manifest-sha256',help='Independently approved exact manifest identity (required for successor profile)'); args=p.parse_args()
    try: print(json.dumps({'status':'PASS','mode':'development only' if args.development else 'publication',**public_gate(args.root.resolve(),args.development,args.approved_manifest_sha256)},indent=2))
    except Exception as e: print('FAIL: '+str(e),file=sys.stderr); sys.exit(1)
