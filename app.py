import json, re, io, zipfile
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
ROOT = Path('/homeassistant')
STORE = ROOT / '.storage'
SECRET = re.compile(r'password|passwd|secret|token|api.?key|credential|authorization|cookie|private.?key', re.I)
def clean(v):
    if isinstance(v, dict):
        return {k: '[REDACTED]' if SECRET.search(k) else clean(x) for k,x in v.items()}
    if isinstance(v, list): return [clean(x) for x in v]
    if isinstance(v, str) and re.search(r'https?://|rtsp://|!secret|Bearer |-----BEGIN |eyJ[A-Za-z0-9_-]+\.', v, re.I): return '[REDACTED: review original locally]'
    return v
def collect():
    out, errors = {}, []
    names = ['lovelace','lovelace_dashboards','lovelace_resources','core.entity_registry','core.device_registry','core.area_registry','core.floor_registry']
    names += [p.name for p in STORE.glob('lovelace.*') if p.is_file()]
    fields = {
        'core.entity_registry': ('entities', {'entity_id','name','original_name','platform','device_id','area_id','disabled_by','hidden_by','icon'}),
        'core.device_registry': ('devices', {'id','name','name_by_user','area_id','manufacturer','model','disabled_by'}),
        'core.area_registry': ('areas', {'id','name','floor_id','icon'}),
        'core.floor_registry': ('floors', {'floor_id','name','level','icon'})}
    for name in sorted(set(names)):
        p = STORE / name
        if not p.is_file() or p.is_symlink(): continue
        try:
            if p.stat().st_size > 20_000_000: raise ValueError('too large')
            data = json.loads(p.read_text())
            if name in fields:
                key, allowed = fields[name]
                data = {key:[{k:v for k,v in x.items() if k in allowed} for x in data['data'][key]]}
            out[name+'.json'] = clean(data)
        except Exception: errors.append(name)
    out['inventory.json'] = {'version': (ROOT/'.HA_VERSION').read_text().strip() if (ROOT/'.HA_VERSION').is_file() else 'unknown', 'frontend_components': sorted(p.name for p in (ROOT/'www/community').glob('*') if p.is_dir()), 'theme_files': sorted(p.name for p in (ROOT/'themes').glob('*.yaml')), 'unreadable': errors, 'limitations': 'Storage dashboards only; YAML dashboards and theme contents not included. Review for private data before sharing.'}
    return out
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.client_address[0] != '172.30.32.2':
            self.send_error(403); return
        path = self.path.split('?')[0]
        if path == '/export':
            buf = io.BytesIO()
            with zipfile.ZipFile(buf,'w',zipfile.ZIP_DEFLATED) as z:
                for name,data in collect().items(): z.writestr(name,json.dumps(data,indent=2,ensure_ascii=False))
            body=buf.getvalue()
            self.send_response(200)
            self.send_header('Content-Type','application/zip')
            self.send_header('Content-Disposition','attachment; filename="lovelace-studio-export.zip"')
        elif path == '/':
            body=b'''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Lovelace Studio</title><style>body{font:17px system-ui;background:#111827;color:#eef2ff;max-width:640px;margin:40px auto;padding:20px}section{background:#202b3d;padding:24px;border-radius:20px}a{display:block;background:#a8c7fa;color:#14213a;padding:16px;border-radius:12px;text-align:center;text-decoration:none;font-weight:bold}</style><h1>Lovelace Studio</h1><p>Discovery &amp; Export / 0.1.0 beta</p><section><h2>Export design package</h2><p>Collect storage dashboards, registry metadata and frontend inventory. No automatic uploads or configuration changes.</p><p>Review the ZIP locally before sharing. Redaction is best effort; names and dashboard text may contain private information.</p><a href="./export">Download ZIP</a></section></html>'''
            self.send_response(200)
            self.send_header('Content-Type','text/html; charset=utf-8')
        else:
            self.send_error(404); return
        self.send_header('Cache-Control','no-store')
        self.send_header('Content-Length',str(len(body)))
        self.end_headers()
        self.wfile.write(body)
if __name__ == '__main__':
    ThreadingHTTPServer(('0.0.0.0',8099),Handler).serve_forever()
