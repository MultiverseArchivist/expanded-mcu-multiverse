"""Test-only, guarded HTTPS server. No trust creation, HTTP fallback or browser launch."""
import contextlib
import datetime as dt
import functools
import hashlib
import http.server
import json
import os
from pathlib import Path
import re
import ssl
import stat
import threading
from urllib.parse import urlsplit, unquote
from successor_gate import strict_json

HEX=re.compile(r'[a-f0-9]{64}\Z')
TLS_CASES={'trusted','untrusted-ca','wrong-san','expired-leaf'}
def require(ok, reason):
    if not ok: raise ValueError('HTTPS qualification BLOCKED: '+reason)

def origin_allowed(base, url, method, body):
    try:
        u,b=urlsplit(url),urlsplit(base)
        return (b.scheme=='https' and b.hostname=='127.0.0.1' and b.port is not None
                and (u.scheme,u.netloc)==(b.scheme,b.netloc)
                and not u.username and not u.password and method in ('GET','HEAD') and body is None)
    except ValueError:
        return False

def fixed_file(path, root):
    p=Path(path)
    require(p.is_absolute() and p==p.resolve(strict=True) and p.is_relative_to(root), 'noncanonical or escaping test input')
    require(stat.S_ISREG(p.stat().st_mode) and p.stat().st_nlink==1 and not os.access(p,os.W_OK),'test input must be single-link regular read-only file')
    for parent in (p.parent,*p.parent.parents):
        require(not parent.is_symlink(),'symlink ancestor')
        if parent==root: break
        require(not os.access(parent,os.W_OK),'writable test input directory')
    require(not os.access(root,os.W_OK),'writable trust root')
    return p

def digest(p): return hashlib.sha256(p.read_bytes()).hexdigest()

def validate_receipt(root, receipt, approved_hash, authorization, engine, repo_manifest, scenario, now=None):
    require(type(approved_hash) is str and HEX.fullmatch(approved_hash),'independent receipt pin required')
    require(type(receipt) is dict and set(receipt)=={'schema','authorization','engine','repo_manifest_sha256','scenario','expires_utc','files','trust_evidence_sha256','browser_profile_evidence_sha256'},'receipt fields')
    require(receipt['schema']==1 and type(receipt['schema']) is int and receipt['authorization']==authorization and receipt['engine']==engine and engine in ('chromium','firefox') and receipt['repo_manifest_sha256']==repo_manifest and receipt['scenario']==scenario and scenario in TLS_CASES,'receipt identity mismatch')
    require(all(type(receipt[k]) is str and HEX.fullmatch(receipt[k]) for k in ('trust_evidence_sha256','browser_profile_evidence_sha256')),'independent trust and profile evidence missing')
    expires=receipt['expires_utc']
    require(type(expires) is str and re.fullmatch(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ',expires),'receipt expiry malformed')
    clock=now if now is not None else dt.datetime.now(dt.timezone.utc)
    require(clock < dt.datetime.fromisoformat(expires.replace('Z','+00:00')),'receipt expired')
    require(type(receipt['files']) is dict and set(receipt['files'])=={'ca','leaf','key'},'incomplete TLS file population')
    files={}
    for name,row in receipt['files'].items():
        require(type(row) is dict and set(row)=={'name','sha256'} and type(row['name']) is str and Path(row['name']).name==row['name'] and row['name'] not in ('.','..') and '\\' not in row['name'] and type(row['sha256']) is str and HEX.fullmatch(row['sha256']),'malformed TLS identity')
        files[name]=fixed_file(root/row['name'],root)
        require(digest(files[name])==row['sha256'],'TLS file fingerprint mismatch')
    require(len(set(files.values()))==3,'duplicate TLS file identity')
    return files

def load_receipt(receipt_path, pin, approval, engine, scenario, repository, now=None):
    p=Path(receipt_path)
    require(p.is_absolute() and p.parent==p.parent.resolve(strict=True),'canonical external trust directory required')
    root=p.parent
    require(not root.is_relative_to(repository) and not repository.is_relative_to(root),'trust and repository must be separate')
    p=fixed_file(p,root); raw=p.read_bytes()
    require(len(raw)<=16384 and hashlib.sha256(raw).hexdigest()==pin,'wrong receipt fingerprint')
    rec=strict_json(raw)
    files=validate_receipt(root,rec,pin,approval['authorization'],engine,approval['repository_manifest_sha256'],scenario,now)
    return rec,files

class BoundHandler(http.server.SimpleHTTPRequestHandler):
    # Disallow symlinks, directory listings, traversal and any request outside the exact
    # loopback listener. The authenticated repository must already be read-only.
    def log_message(self,*args): pass
    def setup(self):
        self.request.settimeout(10)
        super().setup()
    def parse_request(self):
        # The server's own record of everything it received, before any decision about it.
        ok=super().parse_request(); log=getattr(self.server,'received',None)
        if ok and log is not None: log.append((self.command,self.path,[list(h) for h in self.headers.items()]))
        return ok
    def do_GET(self): self._guarded(super().do_GET)
    def do_HEAD(self): self._guarded(super().do_HEAD)
    def _guarded(self, action):
        try:
            require(not self.headers.defects,'malformed request header population')
            require(self.headers.get_all('Host')==[f'127.0.0.1:{self.server.server_port}'],'wrong Host header')
            # Inspect the entire parsed field population before serving any bytes.
            require(self.headers.get_all('Transfer-Encoding') is None and self.headers.get_all('Content-Length') in (None,['0']),'ambiguous framing or request body prohibited')
            u=urlsplit(self.path); decoded=unquote(u.path)
            require(not u.scheme and not u.netloc and decoded.startswith('/') and not decoded.startswith('//') and '\\' not in decoded and not any(ord(c)<32 for c in decoded) and not any(x in ('.','..') for x in decoded.split('/')),'invalid request target')
            if decoded=='/': decoded='/index.html'
            path=Path(self.directory)/decoded.lstrip('/')
            require(path.resolve(strict=True)==path and path.is_file() and path.is_relative_to(Path(self.directory)), 'unapproved static path')
        except (OSError,ValueError):
            self.send_error(403); return
        action()
    def list_directory(self,path):
        self.send_error(403); return None

class TLSLoopbackServer(http.server.ThreadingHTTPServer):
    # Bounded handshake on accepted sockets; no blocking TLS accept on the
    # listening socket. A failed handshake is not an HTTP request.
    def get_request(self):
        sock, address = super().get_request()
        try:
            sock.settimeout(10)
            return self.tls_context.wrap_socket(sock, server_side=True), address
        except BaseException:
            sock.close()
            raise

@contextlib.contextmanager
def https_server(docs, receipt_path, receipt_pin, approval, engine, scenario='trusted', received=None):
    docs=Path(docs).resolve(strict=True)
    rec,files=load_receipt(receipt_path,receipt_pin,approval,engine,scenario,docs.parent)
    ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version=ssl.TLSVersion.TLSv1_2
    # Native load checks key/leaf correspondence. Issuer, validity, SAN, EKU and
    # browser trust are independently prequalified and then tested in each engine.
    ctx.load_cert_chain(str(files['leaf']),str(files['key']))
    require(all(digest(p)==rec['files'][k]['sha256'] for k,p in files.items()),'TLS input changed during loading')
    server=TLSLoopbackServer(('127.0.0.1',0),functools.partial(BoundHandler,directory=str(docs)))
    thread=None
    try:
        server.tls_context=ctx; server.received=received
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        yield f'https://127.0.0.1:{server.server_port}/'
    finally:
        if thread is not None and thread.is_alive(): server.shutdown()
        server.server_close()
        if thread is not None: thread.join(15); require(not thread.is_alive(),'server terminal state unknown')
