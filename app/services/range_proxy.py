import urllib.request, threading, http.server, shutil
class RangeProxy:
    def __init__(self, formats):
        self.formats=formats
        formats=self.formats
        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self,*args): pass
            def do_GET(self):
                try:
                    f=formats[int(self.path.strip('/'))]
                    headers=dict(f.get('http_headers',{}))
                    if self.headers.get('Range'):headers['Range']=self.headers['Range']
                    req=urllib.request.Request(f['url'],headers=headers)
                    with urllib.request.urlopen(req,timeout=12) as r:
                        self.send_response(r.status)
                        for k in ('Content-Length','Content-Range','Content-Type','Accept-Ranges'):
                            if r.headers.get(k):self.send_header(k,r.headers[k])
                        self.end_headers()
                        shutil.copyfileobj(r,self.wfile,65536)
                except (BrokenPipeError,ConnectionResetError):pass
                except Exception as e:
                    try:self.send_error(502,str(e))
                    except OSError:pass
        self.server=http.server.ThreadingHTTPServer(('127.0.0.1',0),Handler)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True)
    def __enter__(self):
        self.thread.start()
        return ['http://127.0.0.1:%s/%s'%(self.server.server_port,i) for i in range(len(self.formats))]
    def __exit__(self,*args):
        self.server.shutdown();self.server.server_close()
