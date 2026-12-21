"""Single-roll development launcher. Never opens a user's NegPy database."""

import argparse
import base64
import json
import os
import secrets
import webbrowser
import hashlib
from http.server import HTTPServer, BaseHTTPRequestHandler
from tempfile import TemporaryDirectory
from pathlib import Path
from functools import lru_cache


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path, nargs="?")
    parser.add_argument("--bw", action="store_true")
    parser.add_argument("--no-crop", action="store_true")
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--port", type=int, default=48719)
    args = parser.parse_args()
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    with TemporaryDirectory(prefix="safelight-") as scratch:
        os.environ["NEGPY_USER_DIR"] = scratch
        from PyQt6.QtWidgets import QApplication

        _app = QApplication([])
        from safelight_engine import prepare, render
        from negpy.infrastructure.loaders.constants import SUPPORTED_RAW_EXTENSIONS

        if not args.folder:
            from subprocess import check_output

            args.folder = Path(
                check_output(
                    ["osascript", "-e", 'POSIX path of (choose folder with prompt "Select one roll of scanned negatives")'], text=True
                ).strip()
            )
        folder = args.folder.resolve(strict=True)
        supported = {s.lower() for s in SUPPORTED_RAW_EXTENSIONS}
        import re

        paths = sorted(
            [p for p in folder.iterdir() if not p.name.startswith(".") and p.is_file() and p.suffix.lower() in supported],
            key=lambda p: [(0, int(x)) if x.isdigit() else (1, x.lower()) for x in re.split("(\\d+)", p.name)],
        )
        if not paths:
            parser.error("Folder contains no supported scans")
        print(f"Analyzing {len(paths)} negatives…", flush=True)
        frames = prepare(paths, args.bw, not args.no_crop)
        pictures = []
        for i, frame in enumerate(frames):
            print(f"Straight Proof {i + 1}/{len(frames)}", flush=True)
            pictures.append("data:image/jpeg;base64," + base64.b64encode(render(frame)).decode())
        key = hashlib.sha256(json.dumps([str(folder), args.bw, args.no_crop, [f.asset["hash"] for f in frames]]).encode()).hexdigest()
        token = secrets.token_urlsafe(24)
        bootstrap = json.dumps(dict(folder=folder.name, key=key, images=pictures, bw=args.bw)).replace("<", "\\u003c")
        page = (
            Path(__file__)
            .with_name("safelight_ui.html")
            .read_text()
            .replace("NEGPY_TOKEN", token)
            .replace("NEGPY_BOOTSTRAP", bootstrap)
            .encode()
        )
        host = f"127.0.0.1:{args.port}"

        @lru_cache(maxsize=24)
        def picture(i, params, size, q, m):
            return render(frames[i], params, size, q, m)

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def reply(self, data, mime):
                self.send_response(200)
                self.send_header("Content-Type", mime)
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("X-Frame-Options", "DENY")
                self.end_headers()
                try:
                    self.wfile.write(data)
                except (BrokenPipeError, ConnectionResetError):
                    pass

            def do_GET(self):
                if self.headers.get("Host") != host or self.path != "/" + token:
                    return self.send_error(404)
                self.reply(page, "text/html; charset=utf-8")

            def do_POST(self):
                if self.path != "/" + token or self.headers.get("Host") != host or self.headers.get("Origin") != "http://" + host:
                    return self.send_error(403)
                try:
                    n = int(self.headers.get("Content-Length", 0))
                    if not 0 < n < 512:
                        raise ValueError
                    i, params, size, q, m = json.loads(self.rfile.read(n))
                    if not (
                        type(i) is int
                        and 0 <= i < len(frames)
                        and type(q) is int
                        and 0 <= q < 4
                        and type(m) is bool
                        and type(size) is int
                        and size in (0, 520, 1600)
                        and type(params) is list
                        and len(params) == 5
                        and all(type(v) in (int, float) and -100 <= v <= 100 for v in params)
                    ):
                        raise ValueError
                except (ValueError, TypeError):
                    return self.send_error(400)
                try:
                    data = picture(i, tuple(params), size, q, m) if size else render(frames[i], params, 0, q, m)
                    self.reply(data, "image/jpeg")
                except Exception as exc:
                    print(exc, flush=True)
                    self.send_error(500)

        with HTTPServer(("127.0.0.1", args.port), Handler) as server:
            url = "http://" + host + "/" + token
            print(url, flush=True)
            if not args.no_browser:
                webbrowser.open(url)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass


if __name__ == "__main__":
    main()
