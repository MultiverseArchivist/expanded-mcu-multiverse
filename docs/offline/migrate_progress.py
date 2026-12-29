#!/usr/bin/env python3
"""Migrate Community Edition progress locally. Python 3.9+; standard library only."""
import argparse
import base64
import datetime
import hashlib
import json
import os
import posixpath
import re
import sys
import stat
import struct
import zlib
from contextlib import ExitStack
from urllib.parse import urlsplit
import tempfile
from dataclasses import dataclass
from pathlib import Path
from xml.dom import Node, minidom
import xml.etree.ElementTree as ET
from zipfile import ZIP_DEFLATED, BadZipFile, ZipFile
from xml.parsers.expat import ExpatError

NS = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
REL = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
SHEETS = ('Canon Release Checklist', 'Optional & Excluded', 'Documentaries & Extras')
PROJECT_SHEETS = ('Future Releases', 'Canceled & Reworked')
ID_HEADERS = {'permanent entry id', 'permanent optional id', 'permanent documentary id', 'permanent id'}
HEADERS = {
    'status': {'status', 'viewing status', 'reading status'},
    'rating': {'rating', 'rating (1–10)', 'rating (1-10)', 'personal rating (1–10)', 'personal rating (1-10)'},
    'completed_on': {'completed on', 'completed on (yyyy-mm-dd)', 'completion date'},
    'actual_minutes': {'actual minutes', 'actual time (min)', 'actual viewing minutes', 'actual reading minutes',
                       'actual viewing / reading minutes', 'actual viewing or reading minutes'},
    'personal_notes': {'personal notes', 'my notes', 'user notes'},
    'custom_access': {'my access link', 'custom access link', 'personal access link', 'user access link', 'user-customized access link'},
}
# The only upgrade target accepted. Update it with every release; the release
# tests require it to match docs/releases/latest.json and the browser updater.
OFFICIAL_TARGET_VERSION = '3.3.0'
OFFICIAL_TARGET_FILE = 'MCU_Expanded_Multiverse_Community_v3.3.0_262215DEC26_CST.xlsx'
OFFICIAL_TARGET_SHA256 = 'd2ba6e5d111898d16086b595e32c8160e24a337f172048209dcbee2be379b11d'
# The maintainer's release key: SPKI (DER, base64) of an RSA-3072 key, and the SHA-256 of those bytes.
# The same key is in docs/assets/signature.js and is published at thearchivistsatlas.com.
RELEASE_KEY_ID = 'b7e8198fb7ffe275cbca8ef94a2806d8cee658738e9735a32af94d2432d32271'
RELEASE_KEY_SPKI = 'MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEA3aTR8wRVDLJsvidySY4ruDbRzNSGVDNlxfIWncWka637cCQp8OGgfjj2fEZmZPYloNQPFhW0i8qyfH9BNsrpLifgTvx9iK/y5WRQhc6diBJl/lsPPKOScT82BsF/wOeJqA+FO2vByVVdeioE1tN61iAEKDCWRW09U71otf1jqtqCBuGRFEJOX9VA2U7CIVEoaxYL8EQP9IHoC9v0fxerU7qFAURESwGmIwhAoBy37EQbdt7l90hGnzGWhfkbw2WFWiobEt5XBbd49X4I0JDsXvEvaBIMZZOzfk/4Mk+IB0Sd4hOsAX7v69MJO0oBLvkF8E30SU6Z0m9XqQrjmr7qBQcZZXF6HiMVV+h3h/cGukY91j48cioF6yMnTTgzzOohK8bqzTvs3UzA17mVU/GdGYRlGBaklfwYTwYwGIzqIjrubqRonW6KOjJ+zrAubPbDD4THPAkAyG1r7elZW0FkAw7+CHFQz5lDL4QpQxnMjWsStK58HaMVJwAAnrvwqD7JAgMBAAE='
SPKI_HEAD = bytes.fromhex('308201a2300d06092a864886f70d01010105000382018f003082018a0282018100')
SPKI_TAIL = bytes.fromhex('0203010001')
STATUSES = {x.lower(): x for x in ('Not Started', 'Completed', 'In Progress', 'On Hold')}
# CE-2C public handoff: roles affect navigation/reporting, never permanent ID matching.
HISTORICAL_ROLES = {'aggregate marker', 'excluded unitemized unit'}
ACTIONABLE_ROLES = {'individual', 'unitemized unit'}
ADDRESS = re.compile(r'^([A-Z]+)([0-9]+)$')
ID_PATTERN = re.compile(r'^[A-Z][A-Z0-9]*-[0-9]+$')


# Community XLSX input policy v1. Keep in sync with browser migration.js.
MIB = 1024 * 1024
MAX_COMPRESSED = 25 * MIB
MAX_MEMBER = 32 * MIB
MAX_EXPANDED = 128 * MIB
MAX_MEMBERS = 512
CT = 'application/vnd.openxmlformats-officedocument.'
PACKAGE_REL = 'http://schemas.openxmlformats.org/package/2006/relationships'
TYPES_NS = 'http://schemas.openxmlformats.org/package/2006/content-types'
REL_PREFIX = REL + '/'
PARTS = {
    '[Content_Types].xml': 'types', '_rels/.rels': 'rels',
    'xl/workbook.xml': 'workbook', 'xl/_rels/workbook.xml.rels': 'rels',
    'xl/styles.xml': 'styles', 'xl/sharedStrings.xml': 'sharedStrings',
    'xl/calcChain.xml': 'calcChain', 'docProps/core.xml': 'core-properties',
    'docProps/app.xml': 'extended-properties', 'docProps/custom.xml': 'custom-properties',
}
PART_PATTERNS = [(r'xl/worksheets/(?:sheet[0-9]+|ce2b(?:18|19|20))\.xml', 'worksheet'),
                 (r'xl/worksheets/_rels/(?:sheet[0-9]+|ce2b(?:18|19|20))\.xml\.rels', 'rels'),
                 (r'xl/theme/theme[0-9]+\.xml', 'theme'),
                 (r'xl/metadata[0-9]*\.xml', 'sheetMetadata')]
# Parts Excel adds when a user prints, adds a note or applies a label: owner kind, relationship type
# and content type. Allowed only in the user's own workbooks. Size and checksum are checked, but the
# content is never parsed or copied. Keep in sync with browser migration.js.
MS_REL = 'http://schemas.microsoft.com/office/'
UNREAD_PARTS = [
    (r'xl/printerSettings/printerSettings[0-9]+\.bin', 'worksheet', REL_PREFIX+'printerSettings', CT+'spreadsheetml.printerSettings'),
    (r'xl/comments[0-9]+\.xml', 'worksheet', REL_PREFIX+'comments', CT+'spreadsheetml.comments+xml'),
    (r'xl/drawings/vmlDrawing[0-9]+\.vml', 'worksheet', REL_PREFIX+'vmlDrawing', CT+'vmlDrawing'),
    (r'xl/threadedComments/threadedComment[0-9]+\.xml', 'worksheet', MS_REL+'2017/10/relationships/threadedComment', 'application/vnd.ms-excel.threadedcomments+xml'),
    (r'xl/persons/person[0-9]*\.xml', 'workbook', MS_REL+'2017/10/relationships/person', 'application/vnd.ms-excel.person+xml'),
    (r'docMetadata/LabelInfo\.xml', None, MS_REL+'2020/02/relationships/classificationlabels', 'application/vnd.ms-office.classificationlabels+xml'),
]
REQUIRED = {'[Content_Types].xml', '_rels/.rels', 'xl/workbook.xml', 'xl/_rels/workbook.xml.rels'}
ACTIVE_TAGS = {'externalReferences', 'externalReference', 'externalLink', 'ddeLink', 'oleLink', 'oleObjects',
               'oleObject', 'controls', 'control', 'webPublishObjects', 'queryTable', 'connections', 'connection',
               'customXml', 'legacyDrawing', 'legacyDrawingHF', 'drawing', 'picture', 'vbaProject'}
CONTENT_TYPES = {k: CT+'spreadsheetml.'+v+'+xml' for k,v in {
    'workbook':'sheet.main', 'styles':'styles', 'sharedStrings':'sharedStrings', 'calcChain':'calcChain',
    'worksheet':'worksheet', 'sheetMetadata':'sheetMetadata'}.items()}
CONTENT_TYPES.update({'theme':CT+'theme+xml', 'rels':'application/vnd.openxmlformats-package.relationships+xml',
    'core-properties':'application/vnd.openxmlformats-package.core-properties+xml',
    'extended-properties':CT+'extended-properties+xml', 'custom-properties':CT+'custom-properties+xml'})

def part_kind(name):
    return PARTS.get(name) or next((kind for pattern,kind in PART_PATTERNS if re.fullmatch(pattern,name)), None)

def unread_part(name, own):
    return next((x[1:] for x in UNREAD_PARTS if own and re.fullmatch(x[0], name)), None)

def content_type(name, own):
    unread = unread_part(name, own)
    return unread[2] if unread else CONTENT_TYPES.get(part_kind(name))

def checked_xml_text(data):
    # Reject declarations before parsing; UTF-8 only, including optional BOM.
    text = data.decode('utf-8-sig')
    if '\x00' in text or re.search(r'<!\s*(DOCTYPE|ENTITY)', text, re.I):
        raise ValueError('Unsupported XML declaration or encoding.')
    return text

def parse_xml(data):
    return minidom.parseString(checked_xml_text(data))

def check_xml_part(name, root, names, own=False):
    # ElementTree avoids keeping a second full DOM in memory during preflight.
    kind = part_kind(name)
    if kind == 'types':
        prefix = '{'+TYPES_NS+'}'
        if root.tag != prefix+'Types' or any(item.tag not in (prefix+'Default',prefix+'Override') for item in root):
            raise ValueError('Invalid content type manifest.')
        defaults, overrides = {}, {}
        accepted = {*CONTENT_TYPES.values(), 'application/xml', 'image/png', 'image/jpeg', *(x[3] for x in UNREAD_PARTS if own)}
        for item in root.findall(prefix+'Default'):
            key, value = item.get('Extension',''), item.get('ContentType','')
            if not key or key in defaults or value not in accepted:
                raise ValueError('Unsupported or duplicate workbook content type.')
            defaults[key] = value
        for item in root.findall(prefix+'Override'):
            path, value = item.get('PartName',''), item.get('ContentType','')
            if not path.startswith('/') or path[1:] not in names or path in overrides or content_type(path[1:],own) != value:
                raise ValueError('Unsupported or duplicate workbook content type.')
            overrides[path] = value
        for part in names - {'[Content_Types].xml'}:
            if overrides.get('/'+part, defaults.get(part.rsplit('.',1)[-1])) != content_type(part,own):
                raise ValueError('Missing or inconsistent workbook content type.')
    elif kind == 'rels':
        prefix = '{'+PACKAGE_REL+'}'
        if root.tag != prefix+'Relationships' or any(item.tag != prefix+'Relationship' or len(item) for item in root):
            raise ValueError('Invalid workbook relationship manifest.')
        owner = '' if name == '_rels/.rels' else name.replace('/_rels/', '/').removesuffix('.rels')
        if owner and owner not in names: raise ValueError('Relationship owner is missing.')
        ids = set()
        for item in root:
            rid, typ, target, mode = (item.get(k,'') for k in ('Id','Type','Target','TargetMode'))
            if not rid or rid in ids or not target: raise ValueError('Invalid or duplicate relationship.')
            ids.add(rid)
            if mode == 'External':
                link = urlsplit(target)
                if part_kind(owner) != 'worksheet' or typ != REL_PREFIX+'hyperlink' or not re.match(r'https?://',target,re.I) or link.scheme.lower() not in {'http','https'} or not link.hostname or link.username is not None or re.search(r'[\x00-\x20\\]', target):
                    raise ValueError('Unsupported external workbook relationship. Only ordinary HTTP(S) worksheet hyperlinks are supported.')
                continue
            if mode not in ('','Internal') or re.search(r'[%\\:?#\x00-\x20]', target) or target.startswith('//'):
                raise ValueError('Unsupported internal workbook relationship.')
            resolved = posixpath.normpath(target[1:] if target.startswith('/') else posixpath.join(posixpath.dirname(owner),target))
            if resolved in names and (unread := unread_part(resolved,own)) and unread[:2] == (part_kind(owner),typ): continue
            dest = part_kind(resolved)
            allowed = {'officeDocument':'workbook','core-properties':'core-properties','extended-properties':'extended-properties','custom-properties':'custom-properties'} if not owner else {k:k for k in ('worksheet','styles','theme','sharedStrings','calcChain','sheetMetadata')} if owner == 'xl/workbook.xml' else {}
            short = typ.rsplit('/',1)[-1]
            valid_type = typ == REL_PREFIX+short or short == 'core-properties' and typ in (PACKAGE_REL+'/metadata/core-properties',REL_PREFIX+'metadata/core-properties','http://schemas.openxmlformats.org/officedocument/2006/relationships/metadata/core-properties')
            if not valid_type or not dest or allowed.get(short) != dest or resolved not in names:
                raise ValueError('Unsupported or unresolved workbook relationship.')
    else:
        local = {'workbook':'workbook','worksheet':'worksheet','styles':'styleSheet','sharedStrings':'sst','calcChain':'calcChain','sheetMetadata':'metadata','theme':'theme','core-properties':'coreProperties','extended-properties':'Properties','custom-properties':'Properties'}[kind]
        namespace = {'theme':'http://schemas.openxmlformats.org/drawingml/2006/main','core-properties':'http://schemas.openxmlformats.org/package/2006/metadata/core-properties','extended-properties':REL.rsplit('/',1)[0]+'/extended-properties','custom-properties':REL.rsplit('/',1)[0]+'/custom-properties'}.get(kind,NS)
        if root.tag != '{'+namespace+'}'+local: raise ValueError('Unexpected workbook XML root or namespace.')
        # A note's anchor in the user's own workbook. The drawing it names is never read.
        anchor = '{'+NS+'}legacyDrawing' if own and kind == 'worksheet' else None
        if any(node.tag.rsplit('}',1)[-1] in ACTIVE_TAGS and node.tag != anchor for node in root.iter()):
            raise ValueError('Unsupported active workbook content.')
        if kind == 'worksheet':
            seen = set(); prefix = '{'+NS+'}'
            for row in root.iter(prefix+'row'):
                r = row.get('r','')
                if not re.fullmatch(r'[1-9][0-9]{0,6}',r) or int(r)>1048576 or r in seen:
                    raise ValueError('Invalid or duplicate worksheet row.')
                seen.add(r); cells = set()
                for c in row.findall(prefix+'c'):
                    a = c.get('r',''); match = ADDRESS.fullmatch(a)
                    if not match or len(match[1])>3 or number(match[1])>16384 or match[2]!=r or a in cells:
                        raise ValueError('Invalid or duplicate worksheet cell address.')
                    cells.add(a)

def check_zip_extra(data):
    # Reject alternate filenames, ZIP64 and encryption extras; reject broken TLV records.
    p=0
    while p<len(data):
        if p+4>len(data): raise ValueError('Malformed ZIP extra field.')
        tag,size=struct.unpack_from('<HH',data,p); p+=4
        if p+size>len(data) or tag in (0x0001,0x7075,0x9901,0x0017):
            raise ValueError('Unsupported or malformed ZIP extra field.')
        p+=size

def screen_archive(path, archive, own=False):
    if path.stat().st_size > MAX_COMPRESSED: raise ValueError('Workbook exceeds 25 MiB compressed limit.')
    archive.fp.seek(0)
    data = archive.fp.read(MAX_COMPRESSED+1)
    if len(data)>MAX_COMPRESSED or len(data)<22: raise ValueError('Invalid ZIP or compressed resource limit.')
    u16=lambda p:struct.unpack_from('<H',data,p)[0]
    u32=lambda p:struct.unpack_from('<I',data,p)[0]
    end=next((p for p in range(len(data)-22,max(-1,len(data)-65558),-1)
              if u32(p)==0x06054b50 and p+22+u16(p+20)==len(data)),None)
    if end is None: raise ValueError('Malformed ZIP end record.')
    count,start,size=u16(end+10),u32(end+16),u32(end+12)
    infos=archive.infolist(); names={i.filename for i in infos}
    if u16(end+4) or u16(end+6) or u16(end+8)!=count or count>MAX_MEMBERS or count!=len(infos) or start+size!=end or len({n.casefold() for n in names})!=count or not REQUIRED<=names:
        raise ValueError('Unsupported ZIP layout, missing, duplicate or excessive archive members.')
    for i in infos:
        if not (part_kind(i.filename) or unread_part(i.filename,own)) or i.orig_filename!=i.filename or i.is_dir() or stat.S_ISLNK(i.external_attr>>16) or i.flag_bits & (1|32|64|8192) or i.compress_type not in (0,8):
            raise ValueError('Unsupported or unsafe workbook archive member: '+i.filename[:120])
        if i.file_size>MAX_MEMBER: raise ValueError('Workbook member exceeds expanded size limit.')
    if sum(i.file_size for i in infos)>MAX_EXPANDED: raise ValueError('Workbook exceeds expanded archive limit.')
    total=0; spans=[]; entries=[]; central=start
    for i in infos:
        if central+46>end or u32(central)!=0x02014b50: raise ValueError('Malformed ZIP central directory.')
        n,extra,comment=u16(central+28),u16(central+30),u16(central+32)
        if central+46+n+extra+comment>end or u16(central+34): raise ValueError('Malformed ZIP central directory.')
        rawname=data[central+46:central+46+n].decode('utf-8')
        flags,method,crc,compressed,expanded,offset=(u16(central+8),u16(central+10),u32(central+16),u32(central+20),u32(central+24),u32(central+42))
        check_zip_extra(data[central+46+n:central+46+n+extra])
        central+=46+n+extra+comment
        if not (part_kind(rawname) or unread_part(rawname,own)) or rawname!=i.filename or i.orig_filename!=i.filename or i.is_dir() or stat.S_ISLNK(i.external_attr>>16) or flags & (1|32|64|8192) or method not in (0,8):
            raise ValueError('Unsupported or unsafe workbook archive member: '+i.filename[:120])
        if (flags,method,crc,compressed,expanded,offset)!=(i.flag_bits,i.compress_type,i.CRC,i.compress_size,i.file_size,i.header_offset): raise ValueError('Inconsistent ZIP central directory.')
        if expanded>MAX_MEMBER: raise ValueError('Workbook member exceeds expanded size limit.')
        if offset+30>start or u32(offset)!=0x04034b50 or u16(offset+6)!=flags or u16(offset+8)!=method: raise ValueError('Malformed ZIP local header.')
        ln,le=u16(offset+26),u16(offset+28); pos=offset+30+ln+le; finish=pos+compressed
        if finish>start or data[offset+30:offset+30+ln].decode('utf-8')!=rawname: raise ValueError('Inconsistent ZIP member name or size.')
        if flags&8:
            if finish+12>start: raise ValueError('Missing ZIP data descriptor.')
            if u32(finish)==0x08074b50: finish+=4
            if finish+12>start or (u32(finish),u32(finish+4),u32(finish+8))!=(crc,compressed,expanded): raise ValueError('Inconsistent ZIP data descriptor.')
            finish+=12
        elif (u32(offset+14),u32(offset+18),u32(offset+22))!=(crc,compressed,expanded): raise ValueError('Inconsistent ZIP local header.')
        check_zip_extra(data[offset+30+ln:pos])
        spans.append((offset,finish)); entries.append((i,pos,compressed,expanded,crc,method))
    spans.sort()
    if central!=end or not spans or spans[-1][1]!=start or any(a!=(spans[j-1][1] if j else 0) for j,(a,b) in enumerate(spans)):
        raise ValueError('Missing or overlapping workbook archive members.')
    for i,pos,compressed,expanded,crc,method in entries:
        # Decode actual raw bytes with bounded output per call. ZipFile.read alone can truncate to a forged declared size.
        chunks=[]; length=0; checksum=0; unread=unread_part(i.filename,own)
        def consume(chunk):
            nonlocal length,total,checksum
            length+=len(chunk); total+=len(chunk)
            if length>expanded or length>MAX_MEMBER or total>MAX_EXPANDED: raise ValueError('Workbook expanded data exceeds resource limit or declared size.')
            checksum=zlib.crc32(chunk,checksum)
            if not unread: chunks.append(chunk)
        stream=zlib.decompressobj(-15) if method==8 else None
        for off in range(pos,pos+compressed,65536):
            chunk=data[off:min(off+65536,pos+compressed)]
            if stream is None: consume(chunk); continue
            while chunk:
                consume(stream.decompress(chunk,65536)); chunk=stream.unconsumed_tail
                if stream.unused_data: raise ValueError('Unexpected trailing compressed data.')
        if stream is not None and (not stream.eof or stream.unused_data or stream.unconsumed_tail): raise ValueError('Incomplete or malformed compressed stream.')
        if length!=expanded or checksum!=crc: raise ValueError('Malformed ZIP member size or checksum.')
        if unread: continue
        try: root=ET.fromstring(checked_xml_text(b''.join(chunks)))
        except ET.ParseError as e: raise ValueError('Invalid XML in '+i.filename+'.') from e
        check_xml_part(i.filename,root,names,own)


def children(node, name):
    return [x for x in node.childNodes if x.nodeType == Node.ELEMENT_NODE and x.localName == name]


def child(node, name):
    return next(iter(children(node, name)), None)


def text(node):
    if node is None:
        return ''
    return ''.join(x.data if x.nodeType in (Node.TEXT_NODE, Node.CDATA_SECTION_NODE)
                   else text(x) if x.nodeType == Node.ELEMENT_NODE else '' for x in node.childNodes)


def rich_text(node):
    return ''.join(text(x) if x.localName == 't' else text(child(x, 't'))
                   for x in node.childNodes if x.nodeType == Node.ELEMENT_NODE and x.localName in ('t', 'r'))


def make(parent, name):
    tag = f'{parent.prefix}:{name}' if parent.prefix else name
    return parent.ownerDocument.createElementNS(NS, tag)


def normal(s):
    return ' '.join(str(s or '').casefold().split())


def number(s):
    val = 0
    for char in s:
        val = val * 26 + ord(char) - 64
    return val


@dataclass(frozen=True)
class Value:
    kind: str
    data: str

    def blank(self):
        return self.data == '' and self.kind != 'formula'


@dataclass
class Entry:
    sheet: str
    row: object
    columns: dict
    values: dict
    title: str
    asset_role: str = ''
    role_present: bool = False

    def location(self):
        return {'sheet': self.sheet, 'row': int(self.row.getAttribute('r')), 'title': self.title}

    def personal(self):
        return {f: v.data for f, v in self.values.items()
                if f in HEADERS and not v.blank() and not (f == 'status' and normal(v.data) == 'not started')}

    def unmatched(self):
        record = {**self.location(), 'personal_fields': self.personal()}
        if (link := self.values.get('legacy_access')) and not link.blank():
            record['prior_provider_link'] = link.data
        return record


class Workbook:
    def __init__(self, path, own=False):
        self.path = path
        if path.stat().st_size > MAX_COMPRESSED: raise ValueError('Workbook exceeds 25 MiB compressed limit.')
        self.archive = ZipFile(path)
        try:
            screen_archive(path, self.archive, own)
            self.load()
        except BaseException:
            self.archive.close()
            raise

    def __enter__(self): return self
    def __exit__(self, *exc): self.archive.close()

    def load(self):
        self.workbook = parse_xml(self.archive.read('xl/workbook.xml'))
        relationships = parse_xml(self.archive.read('xl/_rels/workbook.xml.rels'))
        targets = {x.getAttribute('Id'): x.getAttribute('Target') for x in children(relationships.documentElement, 'Relationship')}
        ss_xml = self.archive.read('xl/sharedStrings.xml') if 'xl/sharedStrings.xml' in self.archive.namelist() else None
        self.shared = [rich_text(x) for x in children(parse_xml(ss_xml).documentElement, 'si')] if ss_xml else []
        props = child(self.workbook.documentElement, 'workbookPr')
        self.date1904 = props is not None and props.getAttribute('date1904') in ('1', 'true')
        self.docs = {}
        self.paths = {}
        self.index = {}
        self.duplicates = {}
        self.missing = []
        self.legacy_project_sheets = []
        self.edition = None
        for tab in children(child(self.workbook.documentElement, 'sheets'), 'sheet'):
            name = tab.getAttribute('name')
            target = targets[tab.getAttributeNS(REL, 'id')]
            part = target.lstrip('/') if target.startswith('/') else posixpath.normpath(posixpath.join('xl', target))
            if not name or name in self.paths or part in self.paths.values() or part_kind(part) != 'worksheet' or part not in self.archive.namelist(): raise ValueError('Invalid or duplicate workbook worksheet mapping.')
            self.paths[name] = part
            if name == 'Dashboard':
                title = next(iter(parse_xml(self.archive.read(part)).getElementsByTagNameNS(NS, 'c')), None)
                found = title is not None and title.getAttribute('r') == 'A1' and re.search(r'Community v([0-9]+[.][0-9]+[.][0-9]+)', self.parse(title).data)
                self.edition = found[1] if found else None
            if name in SHEETS + PROJECT_SHEETS:
                self.read_inventory(name, part, optional=name in PROJECT_SHEETS)
        if not set(SHEETS) <= self.docs.keys():
            raise ValueError('Expected the Main, Optional & Excluded, and Documentaries & Extras inventory sheets.')

    def parse(self, c):
        t = c.getAttribute('t')
        raw = text(child(c, 'v'))
        if child(c, 'f') is not None:
            return Value('formula', '=' + text(child(c, 'f')))
        if t == 's':
            if not re.fullmatch(r'[0-9]+',raw) or int(raw)>=len(self.shared): raise ValueError('Invalid shared string reference.')
            return Value('text', self.shared[int(raw)])
        if t == 'inlineStr':
            return Value('text', rich_text(child(c, 'is')))
        return Value({'str': 'text', 'd': 'date', 'e': 'error', 'b': 'boolean'}.get(t, 'number'), raw)

    def read_inventory(self, name, part, optional=False):
        doc = parse_xml(self.archive.read(part))
        self.docs[name] = doc
        rows = children(child(doc.documentElement, 'sheetData'), 'row')
        row1 = next(row for row in rows if row.getAttribute('r') == '1')
        labels = {ADDRESS.fullmatch(c.getAttribute('r'))[1]: normal(self.parse(c).data) for c in children(row1, 'c')}
        found = [col for col, label in labels.items() if label in ID_HEADERS]
        if optional and not found:
            self.legacy_project_sheets.append(name)
            return  # Earlier editions had no project IDs. Never guess by title.
        if len(found) != 1:
            raise ValueError(f'{name} must have exactly one permanent ID column.')
        id_col = found[0]
        fields = {}
        for field, names in HEADERS.items():
            matches = [c for c, label in labels.items() if label in names]
            if len(matches) > 1:
                raise ValueError(f'{name} has more than one column for {field}.')
            if matches:
                fields[field] = matches[0]
        # The Main provider field contains official metadata, even if an owner edited it.
        optional_legacy = {'watch or read link', 'public provider / store link',
                           'watch / read url (dashboard lookup)', 'watch / read url', 'watch or read url'}
        for c, label in labels.items():
            if label in optional_legacy and 'legacy_access' not in fields:
                fields['legacy_access'] = c
            if label in {'minutes (est.)', 'minutes (estimated)'}:
                fields['legacy_minutes'] = c
            if label in {'notes', 'content notes', 'runtime / access notes'}:
                fields['legacy_notes'] = c
        role_cols = [c for c, label in labels.items() if label == 'asset role']
        if len(role_cols) > 1:
            raise ValueError(f'{name} has more than one Asset role column.')
        role_col = role_cols[0] if role_cols else None
        title_col = next((c for c, label in labels.items() if label in {'title / episode', 'title', 'project / original title'}), 'B')
        for row in rows:
            if row is row1:
                continue
            by_column = {ADDRESS.fullmatch(c.getAttribute('r'))[1]: c for c in children(row, 'c')}
            def v(col):
                return self.parse(by_column[col]) if col in by_column else Value('text', '')
            title = v(title_col).data
            pid_value = v(id_col)
            pid = pid_value.data.strip().upper()
            fields_here = {f: v(c) for f, c in fields.items()}
            role = v(role_col).data if role_col else ''
            entry = Entry(name, row, fields, fields_here, title, role, bool(role_col))
            if not pid and not title and not entry.personal():
                continue
            if pid_value.kind != 'text' or not ID_PATTERN.fullmatch(pid):
                self.missing.append({'id': pid_value.data, **entry.unmatched()})
                continue
            if pid in self.index:
                self.duplicates.setdefault(pid, [self.index[pid].location()]).append(entry.location())
                continue
            self.index[pid] = entry

    def set_opening_positions(self):
        # Read the actual post-transfer cell, not the pre-migration snapshot.
        for name in SHEETS:
            doc = self.docs[name]
            entries = sorted((e for e in self.index.values() if e.sheet == name),
                             key=lambda e: int(e.row.getAttribute('r')))
            def unfinished(e):
                if normal(e.asset_role) in HISTORICAL_ROLES:
                    return False
                col = e.columns.get('status')
                c = next((c for c in children(e.row, 'c') if c.getAttribute('r') == col + e.row.getAttribute('r')), None) if col else None
                return c is None or normal(self.parse(c).data) != 'completed'
            entry = next((e for e in entries if unfinished(e)), None)
            if entry is None:
                entry = next((e for e in entries if normal(e.asset_role) not in HISTORICAL_ROLES), None)
            row = entry.row.getAttribute('r') if entry else '2'
            view = child(child(doc.documentElement, 'sheetViews'), 'sheetView')
            if view is None:
                continue
            pane = child(view, 'pane')
            if pane is not None and pane.getAttribute('state') in ('frozen', 'frozenSplit'):
                pane.setAttribute('topLeftCell', 'C' + row)
                for selection in children(view, 'selection'):
                    side = selection.getAttribute('pane')
                    if side in ('bottomLeft', 'bottomRight'):
                        cell = ('A' if side == 'bottomLeft' else 'C') + row
                        selection.setAttribute('activeCell', cell)
                        selection.setAttribute('sqref', cell)
                        selection.setAttribute('activeCellId', '0')
            else:
                view.setAttribute('topLeftCell', 'A' + row)
                for selection in children(view, 'selection'):
                    selection.setAttribute('activeCell', 'A' + row)
                    selection.setAttribute('sqref', 'A' + row)
                    selection.setAttribute('activeCellId', '0')

    def write(self, destination):
        self.set_opening_positions()
        props = child(self.workbook.documentElement, 'calcPr')
        if props is None:
            props = make(self.workbook.documentElement, 'calcPr')
            ext = child(self.workbook.documentElement, 'extLst')
            self.workbook.documentElement.insertBefore(props, ext)
        for key, val in {'calcMode': 'auto', 'fullCalcOnLoad': '1'}.items():
            props.setAttribute(key, val)
        if props.hasAttribute('forceFullCalc'):
            props.removeAttribute('forceFullCalc')  # It makes Excel treat every save as unfinished.
        replacements = {'xl/workbook.xml': self.workbook.toxml(encoding='UTF-8')}
        for tab, part in self.paths.items():
            doc = self.docs.get(tab) or parse_xml(self.archive.read(part))
            # Stale XLSX caches can mask changes in some Calc configurations.
            for formula in doc.getElementsByTagNameNS(NS, 'f'):
                cell = formula.parentNode
                if cell.localName == 'c':
                    for node in children(cell, 'v'):
                        cell.removeChild(node)
            replacements[part] = doc.toxml(encoding='UTF-8')
        with ZipFile(destination, 'w', ZIP_DEFLATED) as out:
            for info in self.archive.infolist():
                out.writestr(info, replacements.get(info.filename) or self.archive.read(info.filename))


def put(entry, field, value):
    col = entry.columns[field]
    address = col + entry.row.getAttribute('r')
    cells = children(entry.row, 'c')
    c = next((x for x in cells if x.getAttribute('r') == address), None)
    if c is None:
        c = make(entry.row, 'c')
        c.setAttribute('r', address)
        following = next((x for x in cells if number(ADDRESS.fullmatch(x.getAttribute('r'))[1]) > number(col)), None)
        entry.row.insertBefore(c, following)
    if c.hasAttribute('t'):
        c.removeAttribute('t')
    for node in list(c.childNodes):
        if node.nodeType == Node.ELEMENT_NODE and node.localName in ('v', 'is', 'f'):
            c.removeChild(node)
    if value.kind == 'text':
        c.setAttribute('t', 'inlineStr')
        inline = make(c, 'is')
        t = make(inline, 't')
        t.setAttributeNS('http://www.w3.org/XML/1998/namespace', 'xml:space', 'preserve')
        t.appendChild(c.ownerDocument.createTextNode(value.data))
        inline.appendChild(t)
        c.appendChild(inline)
    else:
        if value.kind == 'date':
            c.setAttribute('t', 'd')
        v = make(c, 'v')
        v.appendChild(c.ownerDocument.createTextNode(value.data))
        c.appendChild(v)


def checked(field, value, old, new):
    if value.kind in ('formula', 'error', 'boolean'):
        raise ValueError('Only plain personal values can be imported.')
    if field == 'status':
        s = STATUSES.get(normal(value.data))
        if not s:
            raise ValueError('Unknown progress status.')
        return Value('text', s)
    if field in ('rating', 'actual_minutes'):
        import math
        if not re.fullmatch(r'[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?', value.data.strip()):
            raise ValueError('Value is outside the supported range.')
        n = float(value.data)
        if not math.isfinite(n) or not (1 <= n <= 10 if field == 'rating' else n >= 0):
            raise ValueError('Value is outside the supported range.')
        return Value('number', str(n))
    if field == 'completed_on':
        if value.kind == 'number':
            import math
            raw = value.data.strip(' \t\r\n')
            if not re.fullmatch(r'[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?', raw):
                raise ValueError('Invalid spreadsheet completion date.')
            n = float(raw)
            if not math.isfinite(n) or not (0 if old.date1904 else 1) <= n < 2958466 - (1462 if old.date1904 else 0):
                raise ValueError('Invalid spreadsheet completion date.')
            if old.date1904 != new.date1904:
                if not old.date1904 and n < 61:
                    raise ValueError('Early 1900 dates cannot be transferred between date systems.')
                n += 1462 if old.date1904 else -1462
            if not (0 if new.date1904 else 1) <= n < 2958466 - (1462 if new.date1904 else 0):
                raise ValueError('Date is outside the target workbook date system.')
            return Value('number', str(n))
        day = value.data
        if value.kind == 'date':
            # OOXML typed dates may include a time and offset; retain the recorded calendar day.
            match = re.fullmatch(r'([0-9]{4}-[0-9]{2}-[0-9]{2})(?:T(?:[01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9](?:\.[0-9]+)?(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])?)?', day)
            if not match:
                raise ValueError('Invalid completion date. Use YYYY-MM-DD.')
            day = match[1]
        try:
            if not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', day) or datetime.date.fromisoformat(day).year < 1900:
                raise ValueError()
        except ValueError:
            raise ValueError('Invalid completion date. Use YYYY-MM-DD.') from None
        return Value('text', day)
    if field == 'custom_access':
        from urllib.parse import urlsplit
        link = urlsplit(value.data)
        if link.scheme.lower() not in {'https', 'http'} or not link.hostname or link.username:
            raise ValueError('Custom links must be plain HTTP(S) URLs without embedded credentials.')
    return Value('text', value.data)


def staging_file(folder):
    # Unfinished files keep this name, so they cannot be mistaken for a finished upgrade.
    with tempfile.NamedTemporaryFile(dir=folder, prefix='unfinished-upgrade-', suffix='.partial', delete=False) as tmp:
        return Path(tmp.name)


def publish(partial, path):
    """Give a completely written file its final name in one step, without replacing an existing file. The caller removes partial."""
    with partial.open('r+b') as f:
        os.fsync(f.fileno())
    if os.name == 'nt':
        os.rename(partial, path)  # Windows refuses an existing destination.
        return
    try:
        os.link(partial, path)
    except FileExistsError:
        raise
    except OSError:
        # No hard links here (for example, a USB drive). Check, then rename.
        if path.exists():
            raise FileExistsError(f'{path.name} already exists')
        os.rename(partial, path)


def migrate(old, new, baseline, output, report):
    report['duplicates'] = {'old': old.duplicates, 'new': new.duplicates}
    if baseline:
        report['duplicates']['old_baseline'] = baseline.duplicates
    report['missing_or_invalid_ids'] = {'old': old.missing, 'new': new.missing}
    unidentified = {'old': old.legacy_project_sheets, 'new': new.legacy_project_sheets}
    if any(unidentified.values()):
        report['project_sheets_without_ids'] = unidentified
    report['removed'] = [{'id': pid, **e.unmatched()}
                         for pid, e in old.index.items() if pid not in new.index]
    report['new_entries'] = [{'id': pid, **e.location()} for pid, e in new.index.items() if pid not in old.index]
    if any(report['duplicates'].values()) or new.missing:
        report['result'] = 'blocked: duplicate IDs or missing IDs in the target'
        return 2
    if any(re.match(r'xl/(comments|threadedComments/)', n) for n in old.archive.namelist()):
        report['notes_not_copied'] = True
    if old.edition and old.edition == new.edition:
        report['same_edition'] = old.edition
    report['copied_fields'] = {}
    report['moved'] = []
    report['review'] = []
    report['historical_progress'] = []
    # Validate explicit target roles only on released inventory. Legacy targets
    # lack this metadata; Future Releases has a distinct project lifecycle.
    role_aware = any(e.role_present for e in new.index.values() if e.sheet in SHEETS)
    unknown = [pid for pid, e in new.index.items() if e.sheet in SHEETS and role_aware
               and (not e.role_present or normal(e.asset_role) not in ACTIONABLE_ROLES | HISTORICAL_ROLES)]
    if unknown:
        report['result'] = 'blocked: invalid or unsupported workbook'
        report['error_context'] = 'new'
        report['error'] = 'Unknown or missing Asset role in released target inventory.'
        report['invalid_asset_role_ids'] = unknown
        return 2
    contamination = [pid for pid, entry in new.index.items() if set(entry.personal()) - {'legacy_access'}]
    if contamination:
        report['result'] = 'blocked: target must be a fresh workbook with default progress'
        report['target_has_progress'] = contamination
        report['target_progress_entries'] = [{'id': pid, **new.index[pid].location()} for pid in contamination]
        return 2
    for pid, src in old.index.items():
        dst = new.index.get(pid)
        if dst is None:
            continue
        if src.sheet != dst.sheet:
            report['moved'].append({'id': pid, 'from': src.sheet, 'to': dst.sheet})
        values = dict(src.values)
        original = baseline.index.get(pid) if baseline else None
        for field, label in [('legacy_minutes', 'old planning minutes'), ('legacy_notes', 'old content notes')]:
            legacy_value = values.pop(field, Value('text', ''))
            if original and not legacy_value.blank() and legacy_value != original.values.get(field, Value('text', '')):
                report['review'].append({'id': pid, 'field': label, 'old_value': legacy_value.data, **dst.location(),
                                         'reason': 'Edited official metadata field. Review for personal data to save separately.'})
        custom = values.get('custom_access', Value('text', ''))
        legacy = values.pop('legacy_access', Value('text', ''))
        fresh_link = dst.values.get('legacy_access', Value('text', ''))
        if not legacy.blank() and legacy != fresh_link:
            prior_link = original.values.get('legacy_access', Value('text', '')) if original else None
            if prior_link is None or legacy != prior_link:
                if original and custom.blank():
                    values['custom_access'] = legacy
                else:
                    report['review'].append({'id': pid, 'field': 'old provider link', 'old_value': legacy.data,
                                              'new_official_link': fresh_link.data, **dst.location(),
                                              'reason': 'Older official link or user override. Review manually.' if not original else 'A dedicated personal link already exists.'})
        historical = normal(dst.asset_role) in HISTORICAL_ROLES and dst.sheet in SHEETS
        historical_fields = []
        # The target counts any status on a historical row as progress. Carry an explicit
        # Not Started only when the row also has a completion date or rating.
        keep_not_started = historical and any(not values.get(f, Value('text', '')).blank() for f in ('completed_on', 'rating'))
        for field, v in values.items():
            if v.blank() or field == 'status' and normal(v.data) == 'not started' and not keep_not_started:
                continue
            issue = {'id': pid, 'field': field, 'old_value': v.data, **dst.location()}
            if field not in dst.columns:
                report['review'].append({**issue, 'reason': 'The target sheet has no matching dedicated personal field.'})
                continue
            if field == 'custom_access' and not fresh_link.blank() and v != fresh_link:
                report['review'].append({**issue, 'reason': 'Kept the official provider link and copied the separate personal link if valid.', 'new_official_link': fresh_link.data})
            try:
                checked_value = checked(field, v, old, new)
            except ValueError as e:
                report['review'].append({**issue, 'reason': str(e)})
                continue
            # Never overwrite a target formula, even in a recognized input column.
            if dst.values.get(field, Value('text', '')).kind == 'formula':
                report['review'].append({**issue, 'reason': 'Target field contains a formula; preserved target formula.'})
                continue
            put(dst, field, checked_value)
            report['copied_fields'][field] = report['copied_fields'].get(field, 0) + 1
            if historical and field in ('status', 'rating', 'completed_on'):
                historical_fields.append(field)
        if historical_fields:
            report['historical_progress'].append({'id': pid, **dst.location(), 'asset_role': dst.asset_role,
                                                  'copied_fields': sorted(historical_fields)})
    new.write(output)
    report['result'] = 'migrated with items to review' if report['review'] or report['removed'] or old.missing or report.get('notes_not_copied') else 'migrated'
    return 0


def check_official(path):
    if path.stat().st_size > MAX_COMPRESSED or hashlib.sha256(path.read_bytes()).hexdigest() != OFFICIAL_TARGET_SHA256:
        raise ValueError(f'The new workbook is not the official blank Community Edition v{OFFICIAL_TARGET_VERSION} workbook. '
                         'If you downloaded it, do not open it. Download a fresh copy from the project website.')


# A saved copy can't know about a newer edition or a replaced key, so every run says where to look.
NOTICE = (f'This updater installs Community Edition v{OFFICIAL_TARGET_VERSION}. If you saved it a while ago, first check '
          'https://thearchivistsatlas.com/key for the current edition and release key. If either has changed, download a fresh release ZIP.')


def pss_valid(message, signature):
    """RSA-PSS, SHA-256, MGF1-SHA-256, 32-byte salt (RFC 8017, 8.1.2 and 9.1.2) for the built-in 3072-bit key."""
    spki = base64.b64decode(RELEASE_KEY_SPKI, validate=True)
    if (len(spki) != 422 or hashlib.sha256(spki).hexdigest() != RELEASE_KEY_ID
            or not spki.startswith(SPKI_HEAD) or not spki.endswith(SPKI_TAIL)):
        raise ValueError('The release key in this utility is damaged.')
    modulus = int.from_bytes(spki[33:417], 'big')
    number_ = int.from_bytes(signature, 'big')
    if len(signature) != 384 or modulus.bit_length() != 3072 or number_ >= modulus:
        return False
    encoded = pow(number_, 65537, modulus).to_bytes(384, 'big')
    masked, digest = encoded[:351], encoded[351:383]
    if encoded[383] != 0xbc or masked[0] & 0x80:
        return False
    mask = b''.join(hashlib.sha256(digest + i.to_bytes(4, 'big')).digest() for i in range(11))[:351]
    block = bytearray(a ^ b for a, b in zip(masked, mask))
    block[0] &= 0x7f
    if any(block[:318]) or block[318] != 1:
        return False
    return hashlib.sha256(bytes(8) + hashlib.sha256(message).digest() + bytes(block[319:])).digest() == digest


def check_signature(folder):
    """The signed checksum list that comes in the release ZIP must name the official workbook."""
    stop = ' Extract the whole release ZIP again and keep its files together.'
    try:
        listing = (folder / 'SHA256SUMS.txt').read_bytes()
        signed = json.loads((folder / 'SHA256SUMS.sig.json').read_text(encoding='utf-8'))
        signature = base64.b64decode(signed['signature'], validate=True)
        ours = signed['algorithm'] == 'RSA-PSS-SHA256' and signed['keyId'] == RELEASE_KEY_ID
    except (OSError, ValueError, KeyError, TypeError):
        raise ValueError('The signed release list (SHA256SUMS.txt and SHA256SUMS.sig.json) is missing or damaged.' + stop) from None
    if not ours or not pss_valid(listing, signature):
        raise ValueError('The release list signature is not valid.' + stop)
    if f'{OFFICIAL_TARGET_SHA256}  {OFFICIAL_TARGET_FILE}' not in listing.decode('utf-8').split('\n'):
        raise ValueError('The signed release list does not name the official workbook.' + stop)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('old', type=Path, help='Previous Community workbook with your progress')
    parser.add_argument('new', type=Path, help='Fresh Community workbook')
    parser.add_argument('--output', type=Path, default=Path('Community_Migrated.xlsx'))
    parser.add_argument('--report', type=Path, default=Path('Migration_Report.json'))
    parser.add_argument('--old-baseline', type=Path, help='Optional untouched copy of the old edition, for identifying provider link overrides')
    args = parser.parse_args()
    paths = [p.resolve() for p in [args.old, args.new, args.output, args.report] + ([args.old_baseline] if args.old_baseline else [])]
    if len(set(paths)) != len(paths) or args.output.exists() or args.report.exists():
        parser.error('Use distinct inputs and new paths for both output files. If a file from an earlier run already has that name, move it or choose another name.')
    if args.output.suffix.lower() != '.xlsx' or args.report.suffix.lower() != '.json':
        parser.error('Use an .xlsx output and a .json report.')
    if not args.output.parent.is_dir() or not args.report.parent.is_dir():
        parser.error('The output and report folders must exist.')
    report = {'old_workbook': args.old.name, 'new_workbook': args.new.name, 'output': args.output.name}
    staged = []
    print(NOTICE)
    try:
        return run(args, report, staged)
    except KeyboardInterrupt:
        print('Stopped. Your original workbooks are unchanged. If there is no upgraded workbook, run the same command again.', file=sys.stderr)
        return 130
    finally:
        for partial in staged:
            partial.unlink(missing_ok=True)


def run(args, report, staged):
    try:
        staged.append(staging_file(args.output.parent))
        with ExitStack() as stack:
            context = 'old'; old = stack.enter_context(Workbook(args.old, own=True))
            context = 'new'
            check_official(args.new)
            check_signature(Path(__file__).resolve().parent)
            new = stack.enter_context(Workbook(args.new))
            context = 'old_baseline'; baseline = stack.enter_context(Workbook(args.old_baseline, own=True)) if args.old_baseline else None
            context = 'processing'; code = migrate(old, new, baseline, staged[0], report)
    except (ValueError, OSError, KeyError, TypeError, IndexError, StopIteration, ImportError,
            RuntimeError, BadZipFile, ExpatError, AttributeError, UnicodeError, OverflowError, zlib.error, struct.error) as e:
        report.update({'result': 'blocked: processing failed' if context == 'processing' else 'blocked: invalid or unsupported workbook', 'error': str(e), 'error_context': context, 'recovery': 'Keep your originals. Use a supported Community XLSX or a fresh verified target; omit an optional comparison file if it is rejected.'})
        code = 2
    try:
        staged.append(staging_file(args.report.parent))
        staged[1].write_text(json.dumps(report, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
        publish(staged[1], args.report)
    except OSError as e:
        # A successful output is not handed off without its accompanying report.
        print('Could not save migration report. Keep your original inputs; choose new writable output paths. '+str(e), file=sys.stderr)
        return 2
    if code == 0:
        # Last step: once the upgraded workbook has its name, both files are complete.
        try:
            publish(staged[0], args.output)
        except OSError as e:
            args.report.unlink(missing_ok=True)
            print('Could not save the upgraded workbook. Keep your original inputs; choose new writable output paths. '+str(e), file=sys.stderr)
            return 2
    if report.get('same_edition'):
        print(f"Your workbook was already v{report['same_edition']}, so you did not need this upgrade. You can keep using it.")
    print(f"{report['result']}. Report saved to {args.report}.")
    return code


if __name__ == '__main__':
    sys.exit(main())
