"""Versioned synthetic Community input-security fixtures; no private data or dangerous payloads.
Shared by the offline and browser regression suites. Size cases alter declared metadata only;
the understated-size case uses a small benign member to check actual expanded byte accounting.
"""
import struct
import warnings
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED
import xml.etree.ElementTree as ET

VERSION = 'community-input-policy-v1'
MIB = 1024*1024
REL = 'http://schemas.openxmlformats.org/package/2006/relationships'
OFFICE_REL = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
MAIN = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
CT = 'http://schemas.openxmlformats.org/package/2006/content-types'


def rewrite_zip(src, dest, replacements=None, extras=()):
    replacements = replacements or {}
    with ZipFile(src) as z, ZipFile(dest,'w',ZIP_DEFLATED) as out:
        for n in z.namelist(): out.writestr(n,replacements.get(n,z.read(n)))
        with warnings.catch_warnings():
            warnings.simplefilter('ignore',UserWarning)  # intentional duplicate-name fixture
            for n,data in extras: out.writestr(n,data)


def xml(doc): return ET.tostring(doc, encoding='utf-8', xml_declaration=True)


def patch_sizes(src,dest,values):
    """Alter ordinary ZIP32 local + central expanded-size declarations, not compressed payload."""
    data=bytearray(src.read_bytes()); end=data.rfind(b'PK\x05\x06'); count=struct.unpack_from('<H',data,end+10)[0]
    p=struct.unpack_from('<I',data,end+16)[0]
    for _ in range(count):
        assert data[p:p+4]==b'PK\x01\x02'
        n,e,c=struct.unpack_from('<HHH',data,p+28); name=bytes(data[p+46:p+46+n]).decode()
        if name in values:
            offset=struct.unpack_from('<I',data,p+42)[0]
            assert not struct.unpack_from('<H',data,p+8)[0]&8
            struct.pack_into('<I',data,p+24,values[name]); struct.pack_into('<I',data,offset+22,values[name])
        p+=46+n+e+c
    dest.write_bytes(data)


def generate(target,old,tmp):
    """Return actual paths only; expected rejection is explicit in case definitions."""
    f={}
    def path(key):
        f[key]=tmp/(key+'.xlsx'); return f[key]
    with ZipFile(target) as z:
        rels=z.read('xl/_rels/workbook.xml.rels'); sheet=z.read('xl/worksheets/sheet1.xml'); types=z.read('[Content_Types].xml')
        workbook=z.read('xl/workbook.xml')
    rewrite_zip(target,path('unexpected_member'),extras=[('unreviewed.txt',b'harmless synthetic marker')])
    r=ET.fromstring(rels); ET.SubElement(r,'{'+REL+'}Relationship',{'Id':'rIdSynthetic','Type':OFFICE_REL+'/externalLink','Target':'https://example.invalid/test','TargetMode':'External'})
    rewrite_zip(target,path('external_relationship'),{'xl/_rels/workbook.xml.rels':xml(r)})
    rewrite_zip(target,path('macro_part'),extras=[('xl/vbaProject.bin',b'not executable; synthetic marker')])
    rewrite_zip(target,path('unsafe_name'),extras=[('../harmless.xml',b'<marker/>')])
    rewrite_zip(target,path('duplicate_member'),extras=[('xl/workbook.xml',workbook)])
    rewrite_zip(target,path('case_duplicate'),extras=[('XL/workbook.xml',workbook)])
    # Unsupported ZIP extra field declaring an alternate filename (harmless marker).
    with ZipFile(target) as z, ZipFile(path('alternate_name_extra'),'w',ZIP_DEFLATED) as out:
        for n in z.namelist():
            info=ZipInfo(n); info.compress_type=ZIP_DEFLATED
            if n=='xl/workbook.xml': info.extra=struct.pack('<HH',0x7075,1)+b'\x01'
            out.writestr(info,z.read(n))
    rewrite_zip(target,path('malformed_xml'),{'xl/workbook.xml':b'<broken>'})
    rewrite_zip(target,path('malformed_aux_xml'),{'xl/styles.xml':b'<broken>'})
    rewrite_zip(target,path('xml_declaration'),{'xl/workbook.xml':b'<!DOCTYPE workbook [<!ENTITY t "marker">]><workbook/>'})
    doc=ET.fromstring(workbook); ET.SubElement(doc,'{'+MAIN+'}externalReferences'); rewrite_zip(target,path('active_xml'),{'xl/workbook.xml':xml(doc)})
    doc=ET.fromstring(types); ET.SubElement(doc,'{'+CT+'}Override',{'PartName':'/xl/workbook.xml','ContentType':'application/vnd.ms-excel.sheet.macroEnabled.main+xml'});rewrite_zip(target,path('active_content_type'),{'[Content_Types].xml':xml(doc)})
    r=ET.fromstring(rels); ET.SubElement(r,'{'+REL+'}Relationship',{'Id':'rIdSynthetic','Type':OFFICE_REL+'/worksheet','Target':'worksheets/sheet999.xml'}); rewrite_zip(target,path('dangling_relationship'),{'xl/_rels/workbook.xml.rels':xml(r)})
    r=ET.fromstring(rels); r.append(ET.fromstring(ET.tostring(r[0])));rewrite_zip(target,path('duplicate_relationship'),{'xl/_rels/workbook.xml.rels':xml(r)})
    doc=ET.fromstring(sheet); row=doc.find('.//{'+MAIN+'}row'); cell=row.find('{'+MAIN+'}c'); cell.set('r','BAD!');rewrite_zip(target,path('malformed_cell'),{'xl/worksheets/sheet1.xml':xml(doc)})
    # Missing / truncated archive, bad CRC in both headers, and a tiny understated member.
    path('truncated_zip').write_bytes(target.read_bytes()[:-12]); patch_sizes(target,path('understated_size'),{'xl/workbook.xml':10})
    data=bytearray(target.read_bytes()); end=data.rfind(b'PK\x05\x06'); p=struct.unpack_from('<I',data,end+16)[0];off=struct.unpack_from('<I',data,p+42)[0]
    struct.pack_into('<I',data,p+16,0);struct.pack_into('<I',data,off+14,0);path('bad_crc').write_bytes(data)
    patch_sizes(target,path('member_limit'),{'xl/workbook.xml':32*MIB+1})
    with ZipFile(target) as z: names=z.namelist()[:5]
    patch_sizes(target,path('aggregate_limit'),{n:30*MIB for n in names})
    rewrite_zip(target,path('member_count'),extras=[(f'xl/worksheets/sheet{1000+i}.xml',b'<marker/>') for i in range(512)])
    with path('compressed_limit').open('wb') as out:out.truncate(25*MIB+1)
    # A genuine ordinary HTTP(S) worksheet hyperlink on an older source. The accepted target remains unchanged.
    # Also usable as a manual target in the supplemental compatibility check.
    for key,src in [('hyperlink_source',old),('hyperlink_target',target),('file_hyperlink',target)]:
        with ZipFile(src) as z: doc=ET.fromstring(z.read('xl/worksheets/sheet1.xml'))
        h=doc.find('{'+MAIN+'}hyperlinks')
        if h is None:
            h=ET.Element('{'+MAIN+'}hyperlinks'); after={'printOptions','pageMargins','pageSetup','headerFooter','rowBreaks','colBreaks','customProperties','cellWatches','ignoredErrors','smartTags','drawing','legacyDrawing','legacyDrawingHF','picture','oleObjects','controls','webPublishItems','tableParts','extLst'}
            idx=next((i for i,e in enumerate(doc) if e.tag.rsplit('}',1)[-1] in after),len(doc));doc.insert(idx,h)
        ET.SubElement(h,'{'+MAIN+'}hyperlink',{'ref':'A1','{'+OFFICE_REL+'}id':'rIdSynthetic'})
        r=ET.Element('{'+REL+'}Relationships');ET.SubElement(r,'{'+REL+'}Relationship',{'Id':'rIdSynthetic','Type':OFFICE_REL+'/hyperlink','Target':'file:///example.invalid/test' if key=='file_hyperlink' else 'https://example.invalid/community','TargetMode':'External'})
        rewrite_zip(src,path(key),{'xl/worksheets/sheet1.xml':xml(doc)},[('xl/worksheets/_rels/sheet1.xml.rels',xml(r))])
    return f

NEGATIVE = ('unexpected_member','external_relationship','macro_part','unsafe_name','duplicate_member','case_duplicate','alternate_name_extra','malformed_xml','malformed_aux_xml','xml_declaration','active_xml','active_content_type','dangling_relationship','duplicate_relationship','malformed_cell','truncated_zip','understated_size','bad_crc','member_limit','aggregate_limit','member_count','compressed_limit','file_hyperlink')


def security_cases(f):
    reason='invalid or unsupported'
    return [(n,f['old'],f[n],None,reason) for n in NEGATIVE if n in f]+[
        ('unsafe_source',f['unexpected_member'],f['target'],None,reason),
        ('unsafe_baseline',f['old'],f['target'],f['external_relationship'],reason),
        ('hyperlink_source',f['hyperlink_source'],f['target'],f['baseline'],None),
        ('hyperlink_target',f['old'],f['hyperlink_target'],f['baseline'],None)] if 'unexpected_member' in f else []

# Match both implementations' diagnostics rather than accepting unrelated rejection.
DIAGNOSTICS = {
    'unexpected_member': ('archive member',), 'macro_part': ('archive member',),
    'unsafe_name': ('archive member',), 'duplicate_member': ('archive member',),
    'case_duplicate': ('archive member',), 'alternate_name_extra': ('zip extra field','unicode path extra field'),
    'external_relationship': ('external workbook relationship',), 'file_hyperlink': ('external workbook relationship',),
    'dangling_relationship': ('workbook relationship',), 'duplicate_relationship': ('duplicate relationship',),
    'malformed_xml': ('invalid xml',), 'malformed_aux_xml': ('invalid xml',),
    'xml_declaration': ('xml declaration',), 'active_xml': ('active workbook content',),
    'active_content_type': ('workbook content type',), 'malformed_cell': ('cell address',),
    'truncated_zip': ('zip','archive'), 'understated_size': ('declared size','size mismatch','member size'),
    'bad_crc': ('checksum','crc'), 'member_limit': ('expanded size limit','expanded archive resource limit'),
    'aggregate_limit': ('expanded archive','expanded size limit'), 'member_count': ('archive members',),
    'compressed_limit': ('25 mib','compressed limit'), 'unsafe_source': ('archive member',),
    'unsafe_baseline': ('external workbook relationship',),
}

def verify_rejection(name,report):
    if name not in DIAGNOSTICS: return
    expected='old' if name=='unsafe_source' else 'old_baseline' if name=='unsafe_baseline' else 'new'
    if report.get('error_context')!=expected or not any(x in str(report.get('error','')).lower() for x in DIAGNOSTICS[name]):
        raise AssertionError('Unexpected security rejection diagnostic: '+str(report.get('error')))
