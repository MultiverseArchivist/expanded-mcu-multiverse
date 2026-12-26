"""C-7 strict successor controls. No profile activation or local approval generation."""
import hashlib
import json
import re
import subprocess
from pathlib import Path

def require(ok, reason):
    if not ok:
        raise ValueError(reason)

def sha(data):
    return hashlib.sha256(data).hexdigest()

def strict_json(data):
    def pairs(rows):
        out = {}
        for k,v in rows:
            require(k not in out, 'Duplicate JSON key')
            out[k]=v
        return out
    return json.loads(data.decode('utf-8'), object_pairs_hook=pairs,
                      parse_constant=lambda _: (_ for _ in ()).throw(ValueError('Nonfinite JSON')))

def verify_controls(root, profile, approved_manifest):
    require(profile.get('activation') == 'APPROVED' and not profile.get('development_only_offline_divergence'),
            'Successor profile unapproved or staged divergence remains')
    require(isinstance(approved_manifest,str) and re.fullmatch('[0-9a-f]{64}',approved_manifest),
            'Independently approved manifest fingerprint required')
    require(sha((root/'SHA256SUMS.txt').read_bytes()) == approved_manifest, 'Unapproved manifest')
    # External digest must be established by the approving authority, not this repository.
    require(profile['approved_release']=='3.2.0', 'Unapproved successor release')
    target=profile['alignment_target']
    require(target=={'file':'MCU_Expanded_Multiverse_Community_v3.2.0_181209DEC26_CST.xlsx',
                    'sha256':'8f315a4a89a7bfa914532643fb2a372d2eb4d3264c5c3786428d8111573918ad','size':1616988},
            'Wrong approved Method A workbook')
    require(profile['approved_workbooks'][target['file']]['sha256']==target['sha256'], 'Wrong alignment pin')
    pin=profile['signed_metadata']
    if deferred(pin): return
    require(type(pin) is dict and set(pin)=={'envelope_sha256','payload_sha256','sequence'}
            and all(type(pin[k]) is str and re.fullmatch('[0-9a-f]{64}',pin[k]) for k in ('envelope_sha256','payload_sha256'))
            and type(pin['sequence']) is int and 1<=pin['sequence']<=2147483647,'Signed identity and sequence not approved')

def deferred(pin):
    # Explicit, attributable choice only. A missing or empty signed pin is still rejected.
    return type(pin) is dict and set(pin)=={'deferred'} and type(pin['deferred']) is str and re.fullmatch('[A-Za-z0-9][A-Za-z0-9 ._-]{7,119}',pin['deferred']) is not None

def updater_pins(root):
    script=(root/'docs/assets/update.js').read_text(encoding='utf-8')
    found=re.findall(r'const OFFICIAL_TARGET = Object\.freeze\(\{\s*file: "([^"]+)",\s*size: (\d+),\s*sha256: "([0-9a-f]{64})",\s*\}\);',script)
    offline=re.findall(r"^OFFICIAL_TARGET_SHA256 = '([0-9a-f]{64})'$",(root/'docs/offline/migrate_progress.py').read_text(encoding='utf-8'),re.M)
    require(len(found)==1 and len(offline)==1,'Built-in updater fingerprint missing or ambiguous')
    return {'file':found[0][0],'size':int(found[0][1]),'sha256':found[0][2]},offline[0]

def check_deferred(root, profile, unsigned):
    # Signing deferred: nothing may look signed, and both updaters must pin the approved workbook.
    target=profile['alignment_target']; browser,offline=updater_pins(root)
    require(not (root/'docs/releases/latest.signed.json').exists(),'Signed envelope present while signing is deferred')
    trust=re.findall(r'const PRODUCTION_TRUST = Object\.freeze\(\{\s*status: "([a-z]+)"',(root/'docs/assets/release-verifier.js').read_text(encoding='utf-8'))
    require(trust==['unconfigured'],'Production trust configured while signing is deferred')
    require(browser==target and offline==target['sha256'],'Built-in updater fingerprint differs from the approved workbook')
    require((unsigned['file'],unsigned['sha256'])==(target['file'],target['sha256']),'Manifest differs from the approved workbook')

def verify_transitions(old, new, exceptions):
    require(set(old)<=set(new),'Previously published ID lost')
    actual=sorted((pid,old[pid][0],new[pid][0]) for pid in old if old[pid][0]!=new[pid][0])
    expected=[]
    for r in exceptions:
        require(type(r) is dict and set(r)=={'id','from','to'} and all(type(v) is str and v for v in r.values()) and r['from']!=r['to'],'Malformed transition approval')
        expected.append((r['id'],r['from'],r['to']))
    require(len({r[0] for r in expected})==len(expected) and sorted(expected)==actual,'Unapproved or unused cross-sheet ID transition')

def clean_progress(index, roles, sheets, blank_roles):
    observed={}
    for pid,(sheet,_,personal) in index.items():
        blank=blank_roles.get(pid)
        if blank is not None:
            require(blank=={'sheet':sheet,'role':roles[pid]} and roles[pid] in ('aggregate marker','excluded unitemized unit'),'Historical role mismatch')
            observed[pid]=blank
        else:
            require(roles[pid] not in ('aggregate marker','excluded unitemized unit'),'Unapproved historical role')
        require(all(v=='Not Started' if f=='status' and sheets[sheet]!='future' and blank is None else not v for f,v in personal.items()),'Public workbook contains nondefault progress')
    require(observed==blank_roles,'Missing historical role')

def check_binding(root, profile, unsigned, signed):
    expected=profile['alignment_target']
    require(signed['file']==expected['file'] and signed['sha256']==expected['sha256'] and signed['size']==expected['size'],'Signed alignment target mismatch')
    require(signed['sequence']==profile['signed_metadata']['sequence'],'Signed sequence not independently approved')
    for k in ('version','file','sha256','releaseDate','inventory','compatibility','releaseNotes'):
        require(unsigned.get(k)==signed[k],'Signed/unsigned metadata mismatch: '+k)
    require(unsigned.get('distribution')=={k:signed['distribution'][k] for k in ('file','sha256')},'Signed/unsigned distribution mismatch')
    for row in (signed,signed['distribution']):
        name=row['file']; require(Path(name).name==name and '/' not in name and '\\' not in name,'Unsafe signed file')
        data=(root/'docs/releases'/name).read_bytes()
        require(len(data)==row['size'] and sha(data)==row['sha256'],'Signed package size/digest mismatch')

def signed_metadata(root, profile, unsigned):
    # This invokes the actual verifier and its declared production trust. No mock
    # verifier or network is available on this gate path.
    pin=profile['signed_metadata']
    if deferred(pin): return check_deferred(root,profile,unsigned)
    envelope=root/'docs/releases/latest.signed.json'
    require(envelope.is_file() and sha(envelope.read_bytes())==pin['envelope_sha256'],'Missing or unapproved signed envelope')
    result=subprocess.run(['node',str(root/'tools/validation/signed_gate.mjs'),str(root)],
                          check=True,capture_output=True,timeout=30)
    require(result.stdout.endswith(b'\n'), 'Missing canonical gate output')
    canonical=result.stdout[:-1]
    require(sha(canonical)==pin['payload_sha256'],'Unapproved signed payload identity')
    signed=strict_json(canonical)
    check_binding(root,profile,unsigned,signed)
