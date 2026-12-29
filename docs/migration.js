/* Community XLSX migration. Mirrors the local Python utility's data rules. */
(() => {
  "use strict";
  const ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main";
  const rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships";
  const sheets = ["Canon Release Checklist", "Optional & Excluded", "Documentaries & Extras"];
  const projectSheets = ["Future Releases", "Canceled & Reworked"];
  const idHeaders = ["permanent entry id", "permanent optional id", "permanent documentary id", "permanent id"];
  const headers = {
    status: ["status", "viewing status", "reading status"],
    rating: ["rating", "rating (1–10)", "rating (1-10)", "personal rating (1–10)", "personal rating (1-10)"],
    completed_on: ["completed on", "completed on (yyyy-mm-dd)", "completion date"],
    actual_minutes: ["actual minutes", "actual time (min)", "actual viewing minutes", "actual reading minutes", "actual viewing / reading minutes", "actual viewing or reading minutes"],
    personal_notes: ["personal notes", "my notes", "user notes"],
    custom_access: ["my access link", "custom access link", "personal access link", "user access link", "user-customized access link"],
  };
  const legacyHeaders = {
    legacy_access: ["watch or read link", "public provider / store link", "watch / read url (dashboard lookup)", "watch / read url", "watch or read url"],
    legacy_minutes: ["minutes (est.)", "minutes (estimated)"],
    legacy_notes: ["notes", "content notes", "runtime / access notes"],
  };
  const statuses = ["Not Started", "Completed", "In Progress", "On Hold"];
  // CE-2C public handoff: roles affect navigation/reporting, not ID matching.
  const historicalRoles = new Set(["aggregate marker", "excluded unitemized unit"]);
  const actionableRoles = new Set(["individual", "unitemized unit"]);
  const address = /^([A-Z]+)([0-9]+)$/;
  const idFormat = /^[A-Z][A-Z0-9]*-[0-9]+$/;
  const blank = { kind: "text", data: "" };
  const normal = (value) => value.trim().toLowerCase().replace(/\s+/g, " ");
  const empty = (value) => value.data === "" && value.kind !== "formula";
  const same = (a, b) => a.kind === b.kind && a.data === b.data;
  const children = (node, name) => Array.from(node?.children ?? []).filter((el) => el.localName === name);
  const child = (node, name) => children(node, name)[0];
  const text = (node) => node?.textContent ?? "";
  const richText = (node) => Array.from(node?.children ?? []).map((el) => {
    if (el.localName === "t") return text(el);
    return el.localName === "r" ? text(child(el, "t")) : "";
  }).join("");
  const columnOf = (cell) => {
    const match = address.exec(cell.getAttribute("r"));
    if (!match) throw new Error("A workbook cell has an invalid address.");
    return match[1];
  };
  const columnNumber = (col) => [...col].reduce((value, letter) => 26 * value + letter.charCodeAt(0) - 64, 0);
  const element = (parent, name) => parent.ownerDocument.createElementNS(ns, parent.prefix ? `${parent.prefix}:${name}` : name);

  // Community XLSX input policy v1. Keep in sync with offline/migrate_progress.py.
  const MiB = 1024 * 1024;
  const limits = Object.freeze({ compressed: 25 * MiB, member: 32 * MiB, expanded: 128 * MiB, members: 512 });
  const pkgRel = 'http://schemas.openxmlformats.org/package/2006/relationships';
  const typesNS = 'http://schemas.openxmlformats.org/package/2006/content-types';
  const parts = new Map(Object.entries({
    '[Content_Types].xml': 'types', '_rels/.rels': 'rels', 'xl/workbook.xml': 'workbook',
    'xl/_rels/workbook.xml.rels': 'rels', 'xl/styles.xml': 'styles', 'xl/sharedStrings.xml': 'sharedStrings',
    'xl/calcChain.xml': 'calcChain', 'docProps/core.xml': 'core-properties',
    'docProps/app.xml': 'extended-properties', 'docProps/custom.xml': 'custom-properties'
  }));
  const patterns = [[/^xl\/worksheets\/(?:sheet[0-9]+|ce2b(?:18|19|20))\.xml$/, 'worksheet'],
    [/^xl\/worksheets\/_rels\/(?:sheet[0-9]+|ce2b(?:18|19|20))\.xml\.rels$/, 'rels'],
    [/^xl\/theme\/theme[0-9]+\.xml$/, 'theme'], [/^xl\/metadata[0-9]*\.xml$/, 'sheetMetadata']];
  const partKind = name => parts.get(name) ?? patterns.find(([pattern]) => pattern.test(name))?.[1];
  const required = ['[Content_Types].xml','_rels/.rels','xl/workbook.xml','xl/_rels/workbook.xml.rels'];
  const activeTags = new Set(['externalReferences','externalReference','externalLink','ddeLink','oleLink','oleObjects','oleObject',
    'controls','control','webPublishObjects','queryTable','connections','connection','customXml','legacyDrawing','legacyDrawingHF','drawing','picture','vbaProject']);
  const ct = 'application/vnd.openxmlformats-officedocument.';
  const contentTypes = new Map(Object.entries({ workbook: ct+'spreadsheetml.sheet.main+xml', styles: ct+'spreadsheetml.styles+xml',
    sharedStrings: ct+'spreadsheetml.sharedStrings+xml', calcChain: ct+'spreadsheetml.calcChain+xml',
    worksheet: ct+'spreadsheetml.worksheet+xml', sheetMetadata: ct+'spreadsheetml.sheetMetadata+xml', theme: ct+'theme+xml',
    rels: 'application/vnd.openxmlformats-package.relationships+xml', 'core-properties': 'application/vnd.openxmlformats-package.core-properties+xml',
    'extended-properties': ct+'extended-properties+xml', 'custom-properties': ct+'custom-properties+xml' }));
  // Parts Excel adds when a user prints, adds a note or applies a label: owner kind, relationship type
  // and content type. Allowed only in the user's own workbooks. Size and checksum are checked, but the
  // content is never parsed or copied. Keep in sync with offline migrate_progress.py.
  const msRel = 'http://schemas.microsoft.com/office/';
  const unreadParts = [
    [/^xl\/printerSettings\/printerSettings[0-9]+\.bin$/, 'worksheet', rel+'/printerSettings', ct+'spreadsheetml.printerSettings'],
    [/^xl\/comments[0-9]+\.xml$/, 'worksheet', rel+'/comments', ct+'spreadsheetml.comments+xml'],
    [/^xl\/drawings\/vmlDrawing[0-9]+\.vml$/, 'worksheet', rel+'/vmlDrawing', ct+'vmlDrawing'],
    [/^xl\/threadedComments\/threadedComment[0-9]+\.xml$/, 'worksheet', msRel+'2017/10/relationships/threadedComment', 'application/vnd.ms-excel.threadedcomments+xml'],
    [/^xl\/persons\/person[0-9]*\.xml$/, 'workbook', msRel+'2017/10/relationships/person', 'application/vnd.ms-excel.person+xml'],
    [/^docMetadata\/LabelInfo\.xml$/, undefined, msRel+'2020/02/relationships/classificationlabels', 'application/vnd.ms-office.classificationlabels+xml']];
  const unreadPart = (name, own) => own ? unreadParts.find(([pattern]) => pattern.test(name)) : undefined;
  const contentType = (name, own) => unreadPart(name, own)?.[3] ?? contentTypes.get(partKind(name));
  const roots = { workbook:'workbook', worksheet:'worksheet', styles:'styleSheet', sharedStrings:'sst', calcChain:'calcChain',
    sheetMetadata:'metadata', theme:'theme', 'core-properties':'coreProperties', 'extended-properties':'Properties', 'custom-properties':'Properties' };
  const decoder = new TextDecoder('utf-8', {fatal:true});
  function assertInput(ok, message) { if (!ok) throw new Error(message); }
  function checkZipExtra(bytes) {
    const v=new DataView(bytes.buffer,bytes.byteOffset,bytes.byteLength);let p=0;
    while(p<bytes.length) {
      assertInput(p+4<=bytes.length,'Malformed ZIP extra field.');
      const tag=v.getUint16(p,true),size=v.getUint16(p+2,true);p+=4;
      assertInput(p+size<=bytes.length&&![0x0001,0x7075,0x9901,0x0017].includes(tag),'Unsupported or malformed ZIP extra field.');p+=size;
    }
  }
  // Parse the untrusted central directory before JSZip normalizes names or expands any member.
  // Ordinary single-disk ZIP32 archives only; ZIP64 is unnecessary within these resource ceilings.
  function preflightZip(bytes, own) {
    assertInput(bytes.byteLength <= limits.compressed && bytes.byteLength >= 22, 'Invalid ZIP or workbook exceeds 25 MiB compressed limit.');
    const v = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
    const u16 = p => v.getUint16(p,true), u32 = p => v.getUint32(p,true);
    let end = -1;
    for (let p = bytes.length-22; p >= Math.max(0,bytes.length-65557); p--) {
      if (u32(p)===0x06054b50 && p+22+u16(p+20)===bytes.length) { end=p; break; }
    }
    assertInput(end>=0, 'Malformed ZIP end record.');
    const count=u16(end+10), start=u32(end+16), size=u32(end+12);
    assertInput(!u16(end+4)&&!u16(end+6)&&u16(end+8)===count&&count<=limits.members&&start+size===end, 'Unsupported ZIP layout or excessive archive members.');
    let p=start, total=0;
    const entries=new Map(), folded=new Set(), spans=[];
    for(let j=0;j<count;j++) {
      assertInput(p+46<=end&&u32(p)===0x02014b50,'Malformed ZIP central directory.');
      const flags=u16(p+8), method=u16(p+10), crc=u32(p+16), compressed=u32(p+20), expanded=u32(p+24);
      const n=u16(p+28), extra=u16(p+30), comment=u16(p+32), offset=u32(p+42);
      assertInput(p+46+n+extra+comment<=end && !u16(p+34) && !(flags & (1|32|64|8192)) && [0,8].includes(method) && ((u32(p+38)>>>16)&0xf000)!==0xa000, 'Unsupported or malformed ZIP member.');
      checkZipExtra(bytes.subarray(p+46+n,p+46+n+extra));
      const name=decoder.decode(bytes.subarray(p+46,p+46+n));
      assertInput((partKind(name)||unreadPart(name,own))&&!folded.has(name.toLowerCase()), 'Unsupported, unsafe or duplicate workbook archive member.');
      total+=expanded;
      assertInput(expanded<=limits.member&&total<=limits.expanded,'Workbook exceeds expanded archive resource limit.');
      assertInput(offset+30<=start&&u32(offset)===0x04034b50&&u16(offset+6)===flags&&u16(offset+8)===method, 'Malformed ZIP local header.');
      const ln=u16(offset+26), le=u16(offset+28), data=offset+30+ln+le;
      assertInput(data+compressed<=start&&ln===n&&decoder.decode(bytes.subarray(offset+30,offset+30+ln))===name,'Inconsistent ZIP member name or size.');
      checkZipExtra(bytes.subarray(offset+30+ln,data));
      if (!(flags&8)) assertInput(u32(offset+14)===crc&&u32(offset+18)===compressed&&u32(offset+22)===expanded,'Inconsistent ZIP member header.');
      let finish=data+compressed;
      if(flags&8) {
        assertInput(finish+12<=start,'Missing ZIP data descriptor.');
        if(u32(finish)===0x08074b50) finish+=4;
        assertInput(finish+12<=start&&u32(finish)===crc&&u32(finish+4)===compressed&&u32(finish+8)===expanded,'Inconsistent ZIP data descriptor.');
        finish+=12;
      }
      spans.push([offset,finish]); folded.add(name.toLowerCase()); entries.set(name,{expanded,crc}); p+=46+n+extra+comment;
    }
    spans.sort((a,b)=>a[0]-b[0]);
    assertInput(p===end&&required.every(n=>entries.has(n))&&spans.every((s,i)=>s[0]===(i?spans[i-1][1]:0))&&spans.at(-1)?.[1]===start,'Missing or overlapping workbook archive members.');
    return entries;
  }
  const crcTable=Uint32Array.from({length:256},(_,i)=>{let c=i; for(let j=0;j<8;j++) c=(c&1)?(0xedb88320^(c>>>1)):(c>>>1); return c>>>0;});
  // Bound actual expanded bytes as well as declared lengths; verify CRC before XML processing.
  function boundedMember(file, declared, budget) {
    return new Promise((resolve,reject)=>{
      let count=0, crc=0xffffffff, chunks=[], failed=false;
      const stream=file.internalStream('uint8array');
      const stop=error=>{if(!failed){failed=true;stream.pause();chunks=[];reject(error);}};
      stream.on('data', chunk=>{
        if(failed)return;
        count+=chunk.length; budget.total+=chunk.length;
        if(count>declared.expanded||count>limits.member||budget.total>limits.expanded) {stop(new Error('Workbook expanded data exceeds resource limit or declared size.'));return;}
        for(const b of chunk) crc=(crc>>>8)^crcTable[(crc^b)&255];
        chunks.push(chunk);
      }).on('error',stop).on('end',()=>{
        if(failed)return;
        if(count!==declared.expanded||((crc^0xffffffff)>>>0)!==declared.crc){stop(new Error('Malformed ZIP member size or checksum.'));return;}
        const out=new Uint8Array(count);let off=0;for(const c of chunks){out.set(c,off);off+=c.length;}chunks=[];resolve(out);
      }).resume();
    });
  }
  function parseXML(raw) {
    assertInput(!/\x00|<!\s*(DOCTYPE|ENTITY)/i.test(raw),'Unsupported XML declaration or encoding.');
    const doc=new DOMParser().parseFromString(raw,'application/xml');
    assertInput(!doc.getElementsByTagNameNS('*','parsererror').length,'A workbook part contains invalid XML.');
    return doc;
  }
  function checkXmlPart(name,doc,names,own) {
    const root=doc.documentElement, kind=partKind(name);
    if(kind==='types') {
      assertInput(root.namespaceURI===typesNS&&root.localName==='Types'&&[...root.children].every(n=>n.namespaceURI===typesNS&&['Default','Override'].includes(n.localName)),'Invalid content type manifest.');
      const defaults=new Map(), overrides=new Map(), accepted=new Set([...contentTypes.values(),'application/xml','image/png','image/jpeg',...(own?unreadParts.map(part=>part[3]):[])]);
      for(const item of children(root,'Default')) {
        const key=item.getAttribute('Extension'), val=item.getAttribute('ContentType');
        assertInput(!defaults.has(key)&&accepted.has(val),'Unsupported or duplicate workbook content type.');defaults.set(key,val);
      }
      for(const item of children(root,'Override')) {
        const key=item.getAttribute('PartName'), val=item.getAttribute('ContentType');
        assertInput(key?.startsWith('/')&&names.has(key.slice(1))&&!overrides.has(key)&&contentType(key.slice(1),own)===val,'Unsupported or duplicate workbook content type.');overrides.set(key,val);
      }
      for(const part of names) if(part!=='[Content_Types].xml') assertInput((overrides.get('/'+part)??defaults.get(part.split('.').at(-1)))===contentType(part,own),'Missing or inconsistent workbook content type.');
    } else if(kind==='rels') {
      assertInput(root.namespaceURI===pkgRel&&root.localName==='Relationships'&&[...root.children].every(n=>n.namespaceURI===pkgRel&&n.localName==='Relationship'&&!n.children.length),'Invalid workbook relationship manifest.');
      const owner=name==='_rels/.rels'?'':name.replace('/_rels/','/').slice(0,-5);
      assertInput(!owner||names.has(owner),'Relationship owner is missing.');
      const ids=new Set();
      for(const item of children(root,'Relationship')) {
        const id=item.getAttribute('Id'), type=item.getAttribute('Type')??'', target=item.getAttribute('Target'), mode=item.getAttribute('TargetMode')??'';
        assertInput(id&&!ids.has(id)&&target,'Invalid or duplicate relationship.');ids.add(id);
        if(mode==='External') {
          let url;try{url=new URL(target);}catch{throw new Error('Unsupported external workbook relationship.');}
          assertInput(partKind(owner)==='worksheet'&&type===rel+'/hyperlink'&&/^https?:\/\//i.test(target)&&['https:','http:'].includes(url.protocol)&&url.hostname&&!url.username&&!url.password&&!/[\x00-\x20\\]/.test(target),'Unsupported external workbook relationship. Only ordinary HTTP(S) worksheet hyperlinks are supported.');continue;
        }
        assertInput(['','Internal'].includes(mode)&&!/[%%\\:?#\x00-\x20]/.test(target)&&!target.startsWith('//'),'Unsupported internal workbook relationship.');
        const resolved=new URL(target,'https://workbook.invalid/'+owner).pathname.slice(1);
        const unread=unreadPart(resolved,own);
        if(unread&&names.has(resolved)&&unread[1]===partKind(owner)&&unread[2]===type) continue;
        const short=type.split('/').at(-1), dest=partKind(resolved);
        const allowed=!owner?{officeDocument:'workbook','core-properties':'core-properties','extended-properties':'extended-properties','custom-properties':'custom-properties'}:
          owner==='xl/workbook.xml'?Object.fromEntries(['worksheet','styles','theme','sharedStrings','calcChain','sheetMetadata'].map(k=>[k,k])):{};
        const validType=type===rel+'/'+short||(short==='core-properties'&&[pkgRel+'/metadata/core-properties',rel+'/metadata/core-properties','http://schemas.openxmlformats.org/officedocument/2006/relationships/metadata/core-properties'].includes(type));
        assertInput(validType&&Object.hasOwn(allowed,short)&&allowed[short]===dest&&names.has(resolved),'Unsupported or unresolved workbook relationship.');
      }
    } else {
      const namespace={theme:'http://schemas.openxmlformats.org/drawingml/2006/main','core-properties':'http://schemas.openxmlformats.org/package/2006/metadata/core-properties','extended-properties':'http://schemas.openxmlformats.org/officeDocument/2006/extended-properties','custom-properties':'http://schemas.openxmlformats.org/officeDocument/2006/custom-properties'}[kind]??ns;
      assertInput(root.localName===roots[kind]&&root.namespaceURI===namespace,'Unexpected workbook XML root or namespace.');
      // A note's anchor in the user's own workbook. The drawing it names is never read.
      const anchor=node=>own&&kind==='worksheet'&&node.localName==='legacyDrawing'&&node.namespaceURI===ns;
      for(const node of doc.getElementsByTagName('*')) assertInput(!activeTags.has(node.localName)||anchor(node),'Unsupported active workbook content.');
      if(kind==='worksheet') {
        const seen=new Set();
        for(const row of doc.getElementsByTagNameNS(ns,'row')) {
          const r=row.getAttribute('r');assertInput(/^[1-9][0-9]{0,6}$/.test(r)&&Number(r)<=1048576&&!seen.has(r),'Invalid or duplicate worksheet row.');seen.add(r);
          const cells=new Set();for(const c of children(row,'c')) {
            const a=c.getAttribute('r'), match=address.exec(a);
            assertInput(match&&match[1].length<=3&&columnNumber(match[1])<=16384&&match[2]===r&&!cells.has(a),'Invalid or duplicate worksheet cell address.');cells.add(a);
          }
        }
      }
    }
  }
  async function screenedZip(input, own) {
    assertInput(input.size<=limits.compressed,'Choose a Community workbook smaller than 25 MiB.');
    const bytes=new Uint8Array(await input.arrayBuffer()), entries=preflightZip(bytes,own);
    const zip=await JSZip.loadAsync(bytes), names=new Set(entries.keys()), budget={total:0};
    assertInput(Object.keys(zip.files).length===names.size&&Object.keys(zip.files).every(n=>names.has(n)),'Unexpected ZIP members after parsing.');
    for(const [name,declared] of entries) {
      const file=zip.file(name);assertInput(file,'Workbook archive member missing.');
      const content=await boundedMember(file,declared,budget);
      if(unreadPart(name,own)) continue;
      checkXmlPart(name,parseXML(decoder.decode(content)),names,own);
    }
    return zip;
  }

  async function readXml(zip, path) {
    const file = zip.file(path);
    if (!file) throw new Error(`Workbook part is missing: ${path}.`);
    const raw = await file.async("string");
    const doc = parseXML(raw);
    return { doc, raw };
  }

  function worksheetPath(target) {
    if (!target || /[\\:?#]/.test(target) || target.startsWith("//")) throw new Error("Unsupported worksheet relationship.");
    const path = new URL(target, "https://workbook.invalid/xl/").pathname.slice(1);
    if (!/^xl\/.+\.xml$/.test(path)) throw new Error("Worksheet relationship points outside the workbook.");
    return path;
  }

  function personal(values) {
    return Object.fromEntries(Object.entries(values).filter(([field, value]) =>
      field in headers && !empty(value) && !(field === "status" && normal(value.data) === "not started"))
      .map(([field, value]) => [field, value.data]));
  }

  function unmatched(entry) {
    const result = { ...entry.location, personal_fields: personal(entry.values) };
    const link = entry.values.legacy_access;
    if (link && !empty(link)) result.prior_provider_link = link.data;
    return result;
  }

  async function loadWorkbook(input, own = false) {
    const zip = await screenedZip(input, own);
    const workbook = (await readXml(zip, "xl/workbook.xml")).doc;
    const links = (await readXml(zip, "xl/_rels/workbook.xml.rels")).doc;
    const targets = new Map(children(links.documentElement, "Relationship").map((el) =>
      [el.getAttribute("Id"), el.getAttribute("TargetMode") === "External" ? null : el.getAttribute("Target")]));
    const strings = zip.file("xl/sharedStrings.xml")
      ? children((await readXml(zip, "xl/sharedStrings.xml")).doc.documentElement, "si").map(richText) : [];
    const date1904 = ["1", "true"].includes(child(workbook.documentElement, "workbookPr")?.getAttribute("date1904"));
    const result = { zip, workbook, date1904, paths: new Map(), docs: new Map(), changed: new Set(), index: new Map(), duplicates: {}, missing: [], legacyProjectSheets: [],
      hasNotes: Object.keys(zip.files).some((name) => /^xl\/(comments|threadedComments\/)/.test(name)) };
    function valueOf(cell) {
      if (!cell) return blank;
      const type = cell.getAttribute("t");
      const raw = text(child(cell, "v"));
      const formula = child(cell, "f");
      if (formula) return { kind: "formula", data: "=" + text(formula) };
      if (type === "inlineStr") return { kind: "text", data: richText(child(cell, "is")) };
      if (type === "s") {
        const entry = /^\d+$/.test(raw) ? strings[Number(raw)] : undefined;
        if (entry === undefined) throw new Error("Invalid shared string reference.");
        return { kind: "text", data: entry };
      }
      return { kind: { str: "text", d: "date", e: "error", b: "boolean" }[type] ?? "number", data: raw };
    }
    for (const tab of children(child(workbook.documentElement, "sheets"), "sheet")) {
      const name = tab.getAttribute("name");
      const path = worksheetPath(targets.get(tab.getAttributeNS(rel, "id")));
      assertInput(name && !result.paths.has(name) && !Array.from(result.paths.values()).includes(path) && partKind(path) === "worksheet" && zip.file(path), "Invalid or duplicate workbook worksheet mapping.");
      result.paths.set(name, path);
      if (name === "Dashboard") {
        const title = (await readXml(zip, path)).doc.getElementsByTagNameNS(ns, "c")[0];
        result.edition = title?.getAttribute("r") === "A1" ? /Community v(\d+\.\d+\.\d+)/.exec(valueOf(title).data)?.[1] : undefined;
      }
      if (![...sheets, ...projectSheets].includes(name)) continue;
      const parsed = await readXml(zip, path);
      result.docs.set(name, parsed);
      const rows = children(child(parsed.doc.documentElement, "sheetData"), "row");
      const header = rows.find((row) => row.getAttribute("r") === "1");
      const labels = new Map(children(header, "c").map((cell) => [columnOf(cell), normal(valueOf(cell).data)]));
      const matches = (names) => [...labels].filter(([, label]) => names.includes(label)).map(([col]) => col);
      const ids = matches(idHeaders);
      if (!ids.length && projectSheets.includes(name)) { result.legacyProjectSheets.push(name); continue; }
      if (ids.length !== 1) throw new Error(`${name} must have exactly one permanent ID column.`);
      const columns = {};
      for (const [field, names] of Object.entries({ ...headers, ...legacyHeaders })) {
        const cols = matches(names);
        if (cols.length > 1 && field in headers) throw new Error(`${name} has more than one column for ${field}.`);
        if (cols.length) columns[field] = cols.at(field === "legacy_minutes" || field === "legacy_notes" ? -1 : 0);
      }
      const roleCols = matches(["asset role"]);
      if (roleCols.length > 1) throw new Error(`${name} has more than one Asset role column.`);
      const roleColumn = roleCols[0];
      const titleColumn = matches(["title / episode", "title", "project / original title"])[0] ?? "B";
      for (const row of rows) {
        if (row === header) continue;
        const cells = new Map(children(row, "c").map((cell) => [columnOf(cell), cell]));
        const value = (col) => valueOf(cells.get(col));
        const idValue = value(ids[0]);
        const id = idValue.data.trim().toUpperCase();
        const title = value(titleColumn).data;
        const values = Object.fromEntries(Object.entries(columns).map(([field, col]) => [field, value(col)]));
        const entry = { row, columns, values, assetRole: roleColumn ? value(roleColumn).data : "", rolePresent: Boolean(roleColumn), location: { sheet: name, row: Number(row.getAttribute("r")), title } };
        if (!id && !title && !Object.keys(personal(values)).length) continue;
        if (idValue.kind !== "text" || !idFormat.test(id)) {
          result.missing.push({ id: idValue.data, ...unmatched(entry) });
        } else if (result.index.has(id)) {
          (result.duplicates[id] ??= [result.index.get(id).location]).push(entry.location);
        } else {
          result.index.set(id, entry);
        }
      }
    }
    if (sheets.some((name) => !result.docs.has(name))) throw new Error("Choose a workbook with the three Community inventory worksheets.");
    return result;
  }

  function numeric(value) {
    if (!/^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?$/i.test(value.trim())) return NaN;
    return Number(value);
  }

  function checked(field, value, old, target) {
    if (["formula", "error", "boolean"].includes(value.kind)) throw new Error("Only plain personal values can be imported.");
    if (field === "status") {
      const status = statuses.find((item) => normal(item) === normal(value.data));
      if (!status) throw new Error("Unknown progress status.");
      return { kind: "text", data: status };
    }
    if (["rating", "actual_minutes"].includes(field)) {
      const n = numeric(value.data);
      if (!Number.isFinite(n) || n < (field === "rating" ? 1 : 0) || (field === "rating" && n > 10)) throw new Error("Value is outside the supported range.");
      return { kind: "number", data: String(n) };
    }
    if (field === "completed_on") {
      if (value.kind === "number") {
        const raw = value.data.replace(/^[ \t\r\n]+|[ \t\r\n]+$/g, "");
        let n = /^[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?$/.test(raw) && !/\s/.test(raw) ? Number(raw) : NaN;
        if (!Number.isFinite(n) || n < (old.date1904 ? 0 : 1) || n >= 2958466 - (old.date1904 ? 1462 : 0)) throw new Error("Invalid spreadsheet completion date.");
        if (old.date1904 !== target.date1904) {
          if (!old.date1904 && n < 61) throw new Error("Early 1900 dates cannot be transferred between date systems.");
          n += old.date1904 ? 1462 : -1462;
        }
        if (n < (target.date1904 ? 0 : 1) || n >= 2958466 - (target.date1904 ? 1462 : 0)) throw new Error("Date is outside the target workbook date system.");
        return { kind: "number", data: String(n) };
      }
      let date = value.data;
      if (value.kind === "date") {
        const match = /^([0-9]{4}-[0-9]{2}-[0-9]{2})(?:T(?:[01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9](?:\.[0-9]+)?(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])?)?$/.exec(date);
        if (!match || match[0] !== date) throw new Error("Invalid completion date. Use YYYY-MM-DD.");
        date = match[1];
      }
      const parsed = new Date(date + "T00:00:00Z");
      if (date.length !== 10 || !/^[0-9]{4}-[0-9]{2}-[0-9]{2}$/.test(date) || Number(date.slice(0,4)) < 1900 || Number.isNaN(+parsed) || parsed.toISOString().slice(0, 10) !== date) {
        throw new Error("Invalid completion date. Use YYYY-MM-DD.");
      }
      return { kind: "text", data: date };
    }
    if (field === "custom_access") {
      let url;
      try { url = new URL(value.data); } catch { /* Report invalid links for review. */ }
      if (!/^https?:\/\//i.test(value.data) || !url?.hostname || url.username || url.password) throw new Error("Custom links must be plain HTTP(S) URLs without embedded credentials.");
    }
    return { kind: "text", data: value.data };
  }

  function put(entry, field, value) {
    const col = entry.columns[field];
    const cells = children(entry.row, "c");
    let cell = cells.find((item) => columnOf(item) === col);
    if (!cell) {
      cell = element(entry.row, "c");
      cell.setAttribute("r", col + entry.row.getAttribute("r"));
      const next = cells.find((item) => columnNumber(columnOf(item)) > columnNumber(col));
      entry.row.insertBefore(cell, next ?? null);
    }
    cell.removeAttribute("t");
    for (const el of [...cell.children]) if (["v", "is", "f"].includes(el.localName)) el.remove();
    if (value.kind === "text") {
      cell.setAttribute("t", "inlineStr");
      const inline = cell.appendChild(element(cell, "is"));
      const content = inline.appendChild(element(inline, "t"));
      content.setAttributeNS("http://www.w3.org/XML/1998/namespace", "xml:space", "preserve");
      content.textContent = value.data;
    } else {
      cell.appendChild(element(cell, "v")).textContent = value.data;
    }
  }

  function transfer(old, target, baseline, report) {
    report.duplicates = { old: old.duplicates, new: target.duplicates };
    if (baseline) report.duplicates.old_baseline = baseline.duplicates;
    report.missing_or_invalid_ids = { old: old.missing, new: target.missing };
    if (old.legacyProjectSheets.length || target.legacyProjectSheets.length) report.project_sheets_without_ids = { old: old.legacyProjectSheets, new: target.legacyProjectSheets };
    report.removed = [...old.index].filter(([id]) => !target.index.has(id)).map(([id, entry]) => ({ id, ...unmatched(entry) }));
    report.new_entries = [...target.index].filter(([id]) => !old.index.has(id)).map(([id, entry]) => ({ id, ...entry.location }));
    if (Object.values(report.duplicates).some((group) => Object.keys(group).length) || target.missing.length) {
      report.result = "blocked: duplicate IDs or missing IDs in the target";
      return false;
    }
    if (old.hasNotes) report.notes_not_copied = true;
    if (old.edition && old.edition === target.edition) report.same_edition = old.edition;
    report.copied_fields = {};
    report.moved = [];
    report.review = [];
    report.historical_progress = [];
    const roleAware = [...target.index.values()].some(e => sheets.includes(e.location.sheet) && e.rolePresent);
    const unknown = [...target.index].filter(([, e]) => sheets.includes(e.location.sheet) && roleAware &&
      (!e.rolePresent || (!actionableRoles.has(normal(e.assetRole)) && !historicalRoles.has(normal(e.assetRole))))).map(([id]) => id);
    if (unknown.length) {
      report.result = "blocked: invalid or unsupported workbook";
      report.error_context = "new";
      report.error = "Unknown or missing Asset role in released target inventory.";
      report.invalid_asset_role_ids = unknown;
      return false;
    }
    const dirty = [...target.index].filter(([, entry]) => Object.keys(personal(entry.values)).length).map(([id]) => id);
    if (dirty.length) {
      report.target_progress_entries = dirty.map((id) => ({ id, ...target.index.get(id).location }));
      report.result = "blocked: target must be a fresh workbook with default progress";
      report.target_has_progress = dirty;
      return false;
    }
    for (const [id, source] of old.index) {
      const dst = target.index.get(id);
      if (!dst) continue;
      if (source.location.sheet !== dst.location.sheet) report.moved.push({ id, from: source.location.sheet, to: dst.location.sheet });
      const values = { ...source.values };
      const original = baseline?.index.get(id);
      for (const [field, label] of [["legacy_minutes", "old planning minutes"], ["legacy_notes", "old content notes"]]) {
        const previous = values[field] ?? blank;
        delete values[field];
        if (original && !empty(previous) && !same(previous, original.values[field] ?? blank)) {
          report.review.push({ id, field: label, old_value: previous.data, ...dst.location, reason: "Edited official metadata field. Review for personal data to save separately." });
        }
      }
      const legacy = values.legacy_access ?? blank;
      delete values.legacy_access;
      const fresh = dst.values.legacy_access ?? blank;
      if (!empty(legacy) && !same(legacy, fresh) && (!original || !same(legacy, original.values.legacy_access ?? blank))) {
        if (original && empty(values.custom_access ?? blank)) values.custom_access = legacy;
        else report.review.push({ id, field: "old provider link", old_value: legacy.data, new_official_link: fresh.data, ...dst.location, reason: original ? "A dedicated personal link already exists." : "Older official link or user override. Review manually." });
      }
      const historical = sheets.includes(dst.location.sheet) && historicalRoles.has(normal(dst.assetRole));
      const historicalFields = [];
      // The target counts any status on a historical row as progress. Carry an explicit
      // Not Started only when the row also has a completion date or rating.
      const keepNotStarted = historical && ["completed_on", "rating"].some((f) => !empty(values[f] ?? blank));
      for (const [field, value] of Object.entries(values)) {
        if (empty(value) || (field === "status" && normal(value.data) === "not started" && !keepNotStarted)) continue;
        const issue = { id, field, old_value: value.data, ...dst.location };
        if (!(field in dst.columns)) {
          report.review.push({ ...issue, reason: "The target sheet has no matching dedicated personal field." });
          continue;
        }
        if (field === "custom_access" && !empty(fresh) && !same(value, fresh)) {
          report.review.push({ ...issue, reason: "Kept the official provider link and copied the separate personal link if valid.", new_official_link: fresh.data });
        }
        if (dst.values[field]?.kind === "formula") {
          report.review.push({ ...issue, reason: "Target field contains a formula; preserved target formula." });
          continue;
        }
        try { put(dst, field, checked(field, value, old, target)); }
        catch (error) { report.review.push({ ...issue, reason: error.message }); continue; }
        target.changed.add(dst.location.sheet);
        report.copied_fields[field] = (report.copied_fields[field] ?? 0) + 1;
        if (historical && ["status", "rating", "completed_on"].includes(field)) historicalFields.push(field);
      }
      if (historicalFields.length) report.historical_progress.push({ id, ...dst.location, asset_role: dst.assetRole, copied_fields: historicalFields.sort() });
    }
    report.result = report.review.length || report.removed.length || old.missing.length || report.notes_not_copied ? "migrated with items to review" : "migrated";
    return true;
  }

  // Resolve the earliest unfinished entry after progress has been transferred.
  function setOpeningPositions(target) {
    for (const name of sheets) {
      const parsed = target.docs.get(name);
      if (!parsed) continue;
      const entries = [...target.index.values()].filter(e => e.location.sheet === name)
        .sort((a,b) => Number(a.row.getAttribute("r")) - Number(b.row.getAttribute("r")));
      const entry = entries.find(e => {
        if (historicalRoles.has(normal(e.assetRole))) return false;
        const status = children(e.row, "c").find(c => columnOf(c) === e.columns.status);
        if (!status) return true;
        const value = status.getAttribute("t") === "inlineStr" ? richText(child(status,"is")) : text(child(status,"v"));
        // A shared-string status is unchanged from the loaded target; transferred values are inline strings.
        const resolved = status.getAttribute("t") === "s" ? e.values.status?.data ?? "" : value;
        return normal(resolved) !== "completed";
      });
      const row = (entry ?? entries.find(e => !historicalRoles.has(normal(e.assetRole))))?.row.getAttribute("r") ?? "2";
      const view = child(child(parsed.doc.documentElement,"sheetViews"),"sheetView");
      if (!view) continue;
      const pane = child(view,"pane");
      if (pane && ["frozen","frozenSplit"].includes(pane.getAttribute("state"))) {
        pane.setAttribute("topLeftCell", "C"+row);
        for (const sel of children(view,"selection")) {
          const side = sel.getAttribute("pane");
          if (!["bottomLeft","bottomRight"].includes(side)) continue;
          const cell = (side === "bottomLeft" ? "A" : "C")+row;
          sel.setAttribute("activeCell",cell); sel.setAttribute("sqref",cell); sel.setAttribute("activeCellId","0");
        }
      } else {
        view.setAttribute("topLeftCell","A"+row);
        for (const sel of children(view,"selection")) {
          sel.setAttribute("activeCell","A"+row); sel.setAttribute("sqref","A"+row); sel.setAttribute("activeCellId","0");
        }
      }
      target.changed.add(name);
    }
  }

  async function writeWorkbook(target) {
    setOpeningPositions(target);
    const serialize = (doc) => new XMLSerializer().serializeToString(doc);
    const root = target.workbook.documentElement;
    let calc = child(root, "calcPr");
    if (!calc) {
      calc = element(root, "calcPr");
      const later = ["oleSize", "customWorkbookViews", "pivotCaches", "smartTagPr", "smartTagTypes", "webPublishing", "fileRecoveryPr", "webPublishObjects", "extLst"];
      root.insertBefore(calc, [...root.children].find((node) => later.includes(node.localName)) ?? null);
    }
    for (const [key, value] of Object.entries({ calcMode: "auto", fullCalcOnLoad: "1" })) calc.setAttribute(key, value);
    calc.removeAttribute("forceFullCalc"); // It makes Excel treat every save as unfinished.
    target.zip.file("xl/workbook.xml", serialize(target.workbook), { createFolders: false });
    for (const [name, path] of target.paths) {
      const { doc } = target.docs.get(name) ?? await readXml(target.zip, path);
      let changed = target.changed.has(name);
      for (const f of doc.getElementsByTagNameNS(ns, "f")) {
        if (f.parentElement.localName !== "c") continue;
        for (const cached of children(f.parentElement, "v")) { cached.remove(); changed = true; }
      }
      if (changed) target.zip.file(path, serialize(doc), { createFolders: false });
    }
    return target.zip.generateAsync({ type: "uint8array", compression: "DEFLATE" });
  }

  async function migrate(oldFile, newFile, baselineFile) {
    const report = { old_workbook: oldFile.name, new_workbook: newFile.name, output: "Community_Migrated.xlsx" };
    let errorContext = "old";
    try {
      const old = await loadWorkbook(oldFile, true);
      errorContext = "new";
      const target = await loadWorkbook(newFile);
      errorContext = "old_baseline";
      const baseline = baselineFile ? await loadWorkbook(baselineFile, true) : null;
      errorContext = "processing";
      if (!transfer(old, target, baseline, report)) return { report };
      return { report, workbook: await writeWorkbook(target) };
    } catch (error) {
      return { report: { ...report, result: errorContext === "processing" ? "blocked: processing failed" : "blocked: invalid or unsupported workbook", error: error.message, error_context: errorContext } };
    }
  }

  window.CommunityMigration = Object.freeze({ migrate });
})();
