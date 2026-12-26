#!/usr/bin/env python3
"""Adversarial checks against the actual release gate, using a disposable historical v3.1.0 fixture.
Each case starts from a fixture the gate accepts, changes known paths and requires its own rejection reason."""
import json, shutil, tempfile
from pathlib import Path
from validate import ROOT, PROFILE, require
from legacy_fixture import build, gate, require_clean, reseal, snapshot
from regression import TARGET_NAME, OLD_NAME, rewrite
from zipfile import ZipFile, ZIP_DEFLATED

def run(clean,name,change,reason,path):
    with tempfile.TemporaryDirectory(prefix='mcu-gate-') as d:
        root=Path(d)/'repo'; shutil.copytree(clean,root); before=snapshot(root)
        change(root)
        # Rehash to prove the gate does more than detect stale checksums.
        reseal(root); after=snapshot(root)
        require({n for n in {*before,*after} if before.get(n)!=after.get(n)}=={path,'SHA256SUMS.txt'},'Unexpected fixture change: '+name)
        accepted,detail=gate(root)
        if accepted:raise AssertionError('Gate accepted '+name)
        require(reason in detail,'Unexpected rejection: '+detail); print('PASS gate/'+name+': '+detail,flush=True)

def workbook(root,fields):
    p=root/'docs/releases'/TARGET_NAME; temp=p.with_suffix('.tmp'); rewrite(p,temp,fields); temp.replace(p)

def extra_nested(root):
    p=root/'docs/releases'/next(n for n in PROFILE['approved_distributions'] if 'v3.1.0' in n)
    with ZipFile(p,'a',ZIP_DEFLATED) as z:z.writestr('unreviewed.txt','synthetic private marker')

def changed_manifest(root):
    p=root/'docs/releases/latest.json'; x=json.loads(p.read_text());x['inventory']['main']+=1;p.write_text(json.dumps(x))

def changed_page(root):
    p=root/'docs/index.html';p.write_text(p.read_text()+'\n<!-- synthetic unintended note -->\n')

def bad_link(root):
    p=root/'docs/index.html';p.write_text(p.read_text()+'\n<a href="missing-test.html">Test</a>\n')

def changed_formula(root):
    p=root/'docs/releases'/TARGET_NAME; tmp=p.with_suffix('.tmp')
    with ZipFile(p) as z,ZipFile(tmp,'w',ZIP_DEFLATED) as out:
        for n in z.namelist():
            data=z.read(n)
            if n=='xl/worksheets/sheet1.xml': data=data.replace(b'COUNTA(',b'COUNT(',1)
            out.writestr(n,data)
    tmp.replace(p)

if __name__=='__main__':
    source=snapshot(ROOT); book='docs/releases/'+TARGET_NAME
    with tempfile.TemporaryDirectory(prefix='mcu-gate-clean-') as d:
        clean=build(Path(d)/'repo'); require_clean(clean); print('PASS precondition/clean_fixture_accepted_and_not_publishable',flush=True)
        run(clean,'unexpected_root_file',lambda r:(r/'unreviewed.txt').write_text('synthetic'),'Unapproved/missing repository paths','unreviewed.txt')
        run(clean,'contaminated_public_workbook',lambda r:workbook(r,{'MCU-000001':{'status':'Completed'}}),'nondefault progress',book)
        run(clean,'duplicate_public_id',lambda r:workbook(r,{'MCU-000002':{'id':'MCU-000001'}}),'duplicate/invalid permanent ID',book)
        run(clean,'unexpected_distribution_member',extra_nested,'Unapproved distribution contents','docs/releases/MCU_Community_v3.1.0_Distribution.zip')
        run(clean,'wrong_manifest_inventory',changed_manifest,'Manifest inventory','docs/releases/latest.json')
        run(clean,'unreviewed_public_text',changed_page,'Unapproved public text/code bytes','docs/index.html')
        run(clean,'broken_internal_link',bad_link,'Broken internal website path','docs/index.html')
        run(clean,'changed_formula',changed_formula,'Unapproved formula change',book)
    require(snapshot(ROOT)==source,'Repository changed during test')
    print('8 gate rejection checks passed')
