import os, ssl, subprocess, http.server, urllib.request

CERT, KEY = '/tmp/cert.pem', '/tmp/key.pem'
if not os.path.exists(CERT):
    subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-keyout', KEY, '-out', CERT, '-days', '365', '-nodes', '-subj', '/CN=omnipost'], check=True)

class Proxy(http.server.BaseHTTPRequestHandler):
    def do_GET(self): self._proxy()
    def do_POST(self): self._proxy()
    def do_PUT(self): self._proxy()
    def do_OPTIONS(self): self._proxy()
    def do_HEAD(self): self._proxy()
    def _proxy(self):
        length = int(self.headers.get('Content-Length', 0))
        body = self.rfile.read(length) if length else None
        headers = {k: v for k, v in self.headers.items() if k.lower() != 'host'}
        headers['Host'] = 'localhost:8000'
        req = urllib.request.Request('http://127.0.0.1:8000' + self.path, data=body, headers=headers, method=self.command)
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                self.send_response(r.status)
                for k, v in r.getheaders():
                    if k.lower() not in ('transfer-encoding', 'connection'):
                        self.send_header(k, v)
                self.end_headers()
                self.wfile.write(r.read())
        except urllib.error.HTTPError as e:
            self.send_response(e.code)
            self.end_headers()
            self.wfile.write(e.read())
        except Exception as e:
            self.send_response(502)
            self.end_headers()
            self.wfile.write(str(e).encode())

srv = http.server.ThreadingHTTPServer(('0.0.0.0', 8443), Proxy)
ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
ctx.load_cert_chain(CERT, KEY)
srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
print('SSL Bridge listening on 8443...')
srv.serve_forever()
