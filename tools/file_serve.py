"""Serve one folder read-only on 127.0.0.1 with CORS + Private-Network headers,
so an https page in Chrome can fetch() local files (B站 upload)."""
import os
import sys
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

ROOT, PORT = sys.argv[1], int(sys.argv[2])


class H(SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header('Access-Control-Allow-Origin', self.headers.get('Origin') or '*')
        self.send_header('Access-Control-Allow-Private-Network', 'true')
        self.send_header('Access-Control-Allow-Headers', '*')
        self.send_header('Cache-Control', 'no-store')
        super().end_headers()

    def do_OPTIONS(self):
        self.send_response(204)
        self.end_headers()

    def do_POST(self):
        self.send_error(405)

    def log_message(self, fmt, *args):
        sys.stderr.write('%s\n' % (fmt % args))


ThreadingHTTPServer(('127.0.0.1', PORT), partial(H, directory=ROOT)).serve_forever()
