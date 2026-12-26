"""Stand in for raw.githubusercontent.com so a Micro in Dev Mode installs this checkout.

    python3 tools/serve_update.py [--port 443]

Serves the files listed in package.json, under /eichblatt/litestream/dev/, and the
show list that livemusic.test_update() downloads, so no internet is needed.
Everything else is a 404. The Micro must be made to resolve raw.githubusercontent.com
and storage.googleapis.com to this machine; it does not verify certificates.

Fetch the show list first, while online:
    curl -f --create-dirs -o tools/cache/GratefulDead_vcs.json \\
        https://storage.googleapis.com/spertilo-data/vcs/GratefulDead_vcs.json
"""
import argparse
import json
import ssl
import subprocess
import tempfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOST = "raw.githubusercontent.com"
REPO = "litestream"  # serve any owner/branch: the stock code asks eichblatt, our build asks vikrum
PREFIX = "github:vikrum/litestream/"
MANIFEST = "timemachine/package.json"
VCS_PATH = "/spertilo-data/vcs/GratefulDead_vcs.json"
VCS_FILE = ROOT / "tools/cache/GratefulDead_vcs.json"


def allowed_files():
    urls = json.loads((ROOT / MANIFEST).read_text())["urls"]
    return {MANIFEST} | {url[len(PREFIX):] for _, url in urls if url.startswith(PREFIX)}


class Handler(BaseHTTPRequestHandler):
    timeout = 30

    def do_GET(self):
        # /<owner>/<repo>/<branch>/<file...> -> <file...>, for any owner and branch.
        parts = self.path.split("/")
        name = "/".join(parts[4:]) if len(parts) > 4 and parts[2] == REPO else None
        if self.path == VCS_PATH:
            body = VCS_FILE.read_bytes()
        elif name in allowed_files():
            body = (ROOT / name).read_bytes()
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def finish_request(self, request, client_address):
        # Handshake in the worker thread, so a stalled client cannot block the others.
        request.settimeout(30)
        try:
            with self.context.wrap_socket(request, server_side=True) as tls:
                super().finish_request(tls, client_address)
        except (ssl.SSLError, OSError) as e:
            # A client that rejects our self-signed cert (e.g. a phone) aborts the
            # handshake. The Micro uses CERT_NONE, so it will not. Log one line, no trace.
            print(f"{client_address[0]} handshake aborted: {type(e).__name__}", flush=True)

    def handle_error(self, request, client_address):
        pass  # Errors are already summarized in finish_request.


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--bind", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=443)
    args = parser.parse_args()

    if not VCS_FILE.exists():
        parser.error(f"{VCS_FILE} is missing; see the top of this file")

    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    with tempfile.TemporaryDirectory() as tmp:
        cert, key = f"{tmp}/cert.pem", f"{tmp}/key.pem"
        subprocess.run(
            ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2",
             "-subj", f"/CN={HOST}", "-keyout", key, "-out", cert],
            check=True, capture_output=True,
        )
        context.load_cert_chain(cert, key)

    server = Server((args.bind, args.port), Handler)
    server.context = context
    print(f"Serving {(ROOT / '.VERSION').read_text()} on {args.bind}:{args.port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
