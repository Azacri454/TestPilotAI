"""Local fictional storefront. Each server instance owns its inventory and sessions."""

import html
import threading
from time import sleep
from contextlib import contextmanager
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

BUGS = frozenset({"discount", "reservation", "order", "cart", "stock", "validation", "session"})

CATALOG = [
    ("/catalog", "Product catalog", "catalog"),
    ("/cart", "Shopping cart", "cart"),
    ("/checkout", "Fictional checkout", "checkout"),
    ("/hotel", "Hotel reservations", "hotel"),
    ("/account", "Guest account", "account"),
    ("/health", "Service status", "health"),
]


def form(action, label, fields=""):
    return f'<form method="post" action="{action}">{fields}<button>{label}</button></form>'


def number(key, value):
    return f'<strong data-metric="{key}">{value}</strong>'


def render(path, state, user):
    cart = user["cart"]
    if path == "/":
        return "<h1>Northstar Market & Stays</h1><p>Book a stay or shop our fictional travel collection.</p>"
    if path == "/catalog":
        return f"""<h1>Product catalog</h1><article><h2>Trail bag</h2><p>Unit price $50 · Stock {number('stock', state.stock)}</p>
        {form('/add', 'Add to cart', '<label>Quantity <input name="qty" value="1" required></label>')}</article>"""
    if path == "/cart":
        return f"""<h1>Shopping cart</h1><p>Quantity {number('cart', cart)}</p>
        <p>Total in USD {number('total', cart * (40 if user['promo'] and 'discount' in state.bugs else 45 if user['promo'] else 50))}</p>
        {form('/discount', 'Apply discount', '<label>Promo code <input name="code" value="TRAIL10"></label>')}
        <p>TRAIL10 gives 10% off. <a href="/checkout">Review checkout</a></p>"""
    if path == "/checkout":
        return f"""<h1>Fictional checkout</h1><p>Orders placed for this cart {number('orders', user['orders'])}</p>
        {form('/order', 'Place fictional order')}"""
    if path == "/hotel":
        return f"""<h1>Hotel reservations</h1><p>One room is available for the demo date.</p>
        <p>Confirmed reservations {number('reservations', state.reservations)}</p>
        {form('/reserve', 'Reserve demo room')}"""
    if path == "/account":
        signed_in = int(user["signed_in"])
        return f"""<h1>Guest account</h1><p>Active demo account {number('signed_in', signed_in)}</p>
        {form('/login', 'Sign in as demo guest', '<label>Fictional account <input name="account" value="guest@test.invalid"></label>')}
        <a href="/session/expire">Expire session</a> · <a href="/session/recover">Recover guest session</a>"""
    if path == "/health":
        return '<h1>Service status</h1><p><a href="/api/status">Check inventory API</a></p>'
    return None


class FixtureState:
    def __init__(self, bugs):
        self.bugs = frozenset(bugs)
        self.lock = threading.Lock()
        self.users = {}
        self.stock = 5
        self.reservations = 0

    def reset(self):
        self.users.clear()
        self.stock = 5
        self.reservations = 0

    def get_user(self, sid):
        return self.users.setdefault(sid, dict(cart=0, promo=False, orders=0, signed_in=False, expired=False))

    def submit(self, action, values, user):
        first = lambda key: values.get(key, [""])[0]
        if action == "/add":
            try:
                qty = int(first("qty"))
            except ValueError:
                return "/catalog"
            if 0 < qty <= self.stock or ("validation" in self.bugs and -10 <= qty < 0):
                user["cart"] += qty
            return "/cart"
        if action == "/discount":
            user["promo"] = first("code") == "TRAIL10"
            return "/cart"
        if action == "/order":
            qty = user["cart"]
            duplicate = "order" in self.bugs
            if user["orders"] and duplicate:
                user["orders"] += 1
            elif qty > 0 and qty <= self.stock and not user["orders"]:
                user["orders"] = 1
                self.stock -= qty * (6 if "stock" in self.bugs else 1)
            return "/checkout"
        if action == "/login":
            user["signed_in"] = first("account") == "guest@test.invalid"
            return "/account"
        if action == "/reset":
            self.reset()
            return "/"
        return None


def handler(state):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def reply(self, status, body="", mime="text/html; charset=utf-8", location=None):
            encoded = body.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(encoded)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Set-Cookie", f"sid={self.sid}; HttpOnly; SameSite=Lax; Path=/")
            if location:
                self.send_header("Location", location)
            self.end_headers()
            self.wfile.write(encoded)

        def handle_request(self, method):
            cookies = SimpleCookie(self.headers.get("Cookie", ""))
            candidate = cookies["sid"].value if "sid" in cookies else ""
            path = urlsplit(self.path).path
            if path == "/reserve" and method == "POST":
                return self.reserve(candidate)
            with state.lock:
                self.sid = candidate if candidate in state.users else uuid4().hex
                user = state.get_user(self.sid)
                if method == "POST":
                    length = int(self.headers.get("Content-Length", "0"))
                    if not 0 <= length <= 4096:
                        return self.reply(413)
                    values = parse_qs(self.rfile.read(length).decode("utf-8", "replace"))
                    dest = state.submit(path, values, user)
                    return self.reply(303, location=dest) if dest else self.reply(404)
                if path == "/api/status":
                    return self.reply(200, '{"available":true}', "application/json")
                if path == "/session/expire":
                    user["expired"] = user["signed_in"]
                    user["signed_in"] = False
                    return self.reply(303, location="/account")
                if path == "/session/recover":
                    user["signed_in"] = user["expired"] and "session" not in state.bugs
                    user["expired"] = False
                    return self.reply(303, location="/account")
                if path == "/cart/recover":
                    if "cart" in state.bugs:
                        user["cart"] = 0
                    return self.reply(303, location="/cart")
                body = render(path, state, user)
                if body is None:
                    return self.reply(404, "<h1>Page not found</h1>")
                nav = "".join(f'<a href="{url}" data-workflow="{key}">{html.escape(label)}</a>'
                              for url, label, key in CATALOG)
                self.reply(200, f"""<!doctype html><html lang="en"><meta charset="utf-8">
                <meta name="viewport" content="width=device-width, initial-scale=1">
                <title>Northstar Market & Stays</title>
                <style>body{{background:#eef4f3;color:#173536;margin:0;font:17px system-ui}}
                header,main{{padding:28px max(24px,calc((100% - 900px)/2))}}header{{background:#173536;color:white}}
                nav{{display:flex;gap:18px;flex-wrap:wrap;margin-top:15px}}header a{{color:#b4e6d7}}
                a{{color:#216460}}button{{background:#20645e;color:white;border:0;border-radius:7px;padding:10px 14px;cursor:pointer}}
                input{{padding:9px;margin:6px}}article{{background:white;border-radius:12px;padding:22px}}
                form{{margin:10px 0}}footer{{padding:0 24px}}</style>
                <header><b>NORTHSTAR / MARKET & STAYS</b><nav>{nav}</nav></header><main>{body}</main>
                <footer>{form('/reset', 'Reset fictional fixture')}</footer></html>""")

        def reserve(self, candidate):
            with state.lock:
                self.sid = candidate if candidate in state.users else uuid4().hex
                state.get_user(self.sid)
                available = state.reservations == 0
                vulnerable = "reservation" in state.bugs
                if available and not vulnerable:
                    state.reservations += 1
            if available and vulnerable:
                sleep(0.30)
                with state.lock:
                    state.reservations += 1
            return self.reply(303, location="/hotel")

        def do_GET(self):
            self.handle_request("GET")

        def do_POST(self):
            self.handle_request("POST")

    return Handler


@contextmanager
def fixture(bugs=BUGS, port=0):
    state = FixtureState(bugs)
    server = ThreadingHTTPServer(("127.0.0.1", port), handler(state))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}/", state
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


if __name__ == "__main__":
    import argparse
    import time

    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8081)
    parser.add_argument("--bugs", default=",".join(sorted(BUGS)), help="Comma-separated names, or empty for reference mode")
    args = parser.parse_args()
    bugs = set(filter(None, args.bugs.split(",")))
    if unknown := bugs - BUGS:
        parser.error(f"Unknown fixture defects: {sorted(unknown)}")
    with fixture(bugs, args.port) as (url, _):
        print(url, flush=True)
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            pass
