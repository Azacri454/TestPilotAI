"""Two independent local variants for a repeatable, read-only QA demonstration."""

from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from urllib.parse import urlsplit


@contextmanager
def workshop(broken, port=0):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            path = urlsplit(self.path).path
            if path not in {"/", "/schedule"}:
                self.send_error(404)
                return
            if path == "/":
                minimum, maximum = (12, 6) if broken else (1, 12)
                state = "" if broken else "this.setAttribute('aria-pressed', String(!active))"
                agenda = "other" if broken else "date"
                content = f"""
                <h1>Design workshop</h1><p>Saturday / Studio 2</p>
                <section><label for="seats">Group size</label>
                <input id="seats" type="number" min="{minimum}" max="{maximum}" required>
                <label for="{agenda}">Preferred date</label><input id="date" type="date">
                <p><button aria-pressed="false" onclick="const active=this.getAttribute('aria-pressed')==='true';{state}">
                Show compact view</button></p></section>
                <a href="/schedule">Session schedule</a>"""
            else:
                content = """<h1>Session schedule</h1><section>10:00 / Sketching<br>14:00 / Prototyping</section>
                <a href="/">Back to workshop</a>"""
            html = """<!doctype html><html lang="en"><meta charset="utf-8">
            <meta name="viewport" content="width=device-width, initial-scale=1">
            <title>Studio / Workshops</title><style>
            body{background:#eff3f0;color:#163a36;font:18px/1.6 system-ui;max-width:650px;margin:7vh auto;padding:20px}
            section{background:white;padding:24px;border-radius:16px;margin:24px 0}
            label{display:block;margin-top:12px}input,button{padding:12px;font:inherit;max-width:100%;box-sizing:border-box}
            button{color:white;background:#145e53;border:0;border-radius:8px;cursor:pointer}
            section:has([aria-pressed=true]){padding:10px;line-height:1.1}a{color:#145e53}
            </style><main><b>STUDIO / WORKSHOPS</b>""" + content + "</main></html>"
            body = html.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    with ThreadingHTTPServer(("127.0.0.1", port), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/"
        finally:
            server.shutdown()
            thread.join()


if __name__ == "__main__":
    from threading import Event
    with workshop(True, 18100) as first, workshop(False, 18101) as second:
        print("Defective variant", first, "Reference", second, flush=True)
        Event().wait()
