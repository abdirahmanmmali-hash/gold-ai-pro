"""Built-in web server (Python standard library only) with session login.
- Password from DASH_PASSWORD, compared as a salted PBKDF2 hash in constant time.
- Sessions: random 256-bit tokens in an HttpOnly, SameSite=Strict cookie (Secure over HTTPS), 30 days,
  stored in the database so every device stays signed in across restarts.
- 5 wrong passwords from one address -> locked for 15 minutes."""
import hashlib, hmac, json, mimetypes, os, pathlib, secrets, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs
from app import api, config, db

STATIC = pathlib.Path(config.ROOT, "dashboard").resolve()
PUBLIC = {"/login", "/login.html", "/manifest.json", "/sw.js", "/icon-180.png", "/icon-192.png", "/icon-512.png",
          "/api/login"}
SESSION_DAYS = 30
_SALT = os.urandom(16)
_PW_HASH = None
_fails, _lock = {}, threading.Lock()

def is_local(host):
    return host in ("127.0.0.1", "localhost", "::1")

def _hash(pw):
    return hashlib.pbkdf2_hmac("sha256", pw.encode(), _SALT, 200_000)

def password_ok(pw):
    global _PW_HASH
    if _PW_HASH is None:
        _PW_HASH = _hash(config.DASH_PASSWORD)
    return hmac.compare_digest(_hash(pw or ""), _PW_HASH)

def _sessions():
    return db.get_state("sessions", {}) or {}

def new_session(device):
    tok = secrets.token_urlsafe(32)
    s = {k: v for k, v in _sessions().items() if v["exp"] > time.time()}
    s[hashlib.sha256(tok.encode()).hexdigest()] = {"exp": time.time() + SESSION_DAYS * 86400, "device": device[:80]}
    db.set_state("sessions", s)
    return tok

def session_valid(tok):
    if not tok:
        return False
    v = _sessions().get(hashlib.sha256(tok.encode()).hexdigest())
    return bool(v) and v["exp"] > time.time()

def end_session(tok):
    s = _sessions(); s.pop(hashlib.sha256((tok or "").encode()).hexdigest(), None); db.set_state("sessions", s)

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def _ip(self):
        if config.TRUST_PROXY and self.headers.get("X-Forwarded-For"):
            return self.headers["X-Forwarded-For"].split(",")[-1].strip()
        return self.client_address[0]

    def _https(self):
        return config.TRUST_PROXY and self.headers.get("X-Forwarded-Proto", "") == "https"

    def _cookie(self):
        for part in (self.headers.get("Cookie") or "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == "gold_session":
                return v
        return None

    def _authed(self):
        return not config.DASH_PASSWORD or session_valid(self._cookie())

    def _send(self, code, body, ctype, headers=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "same-origin")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code=200, headers=None):
        self._send(code, json.dumps(obj, default=float).encode(), "application/json", headers)

    def _deny(self, path):
        if path.startswith("/api/"):
            return self._json({"error": "login required"}, 401)
        self._send(303, b"", "text/plain", {"Location": "/login"})

    def _body(self):
        n = min(int(self.headers.get("Content-Length") or 0), 10_000)
        try: return json.loads(self.rfile.read(n) or b"{}")
        except ValueError: return {}

    def _login(self):
        ip = self._ip()
        with _lock:
            f = [t for t in _fails.get(ip, []) if t > time.time() - 900]
            _fails[ip] = f
            if len(f) >= 5:
                return self._json({"error": "Too many attempts. Try again in 15 minutes."}, 429)
        b = self._body()
        ok_user = hmac.compare_digest(str(b.get("user", "")).encode(), config.DASH_USER.encode())
        if not (config.DASH_PASSWORD and ok_user and password_ok(str(b.get("password", "")))):
            with _lock:
                _fails.setdefault(ip, []).append(time.time())
            time.sleep(1.0)
            return self._json({"error": "Wrong user name or password."}, 401)
        tok = new_session(self.headers.get("User-Agent", "device"))
        flags = "HttpOnly; SameSite=Strict; Path=/; Max-Age=" + str(SESSION_DAYS * 86400) + ("; Secure" if self._https() else "")
        self._json({"ok": True}, headers={"Set-Cookie": f"gold_session={tok}; {flags}"})

    def do_POST(self):
        path = urlparse(self.path).path
        if path == "/api/login":
            return self._login()
        if not self._authed():
            return self._deny(path)
        if path == "/api/logout":
            end_session(self._cookie())
            return self._json({"ok": True}, headers={"Set-Cookie": "gold_session=; Max-Age=0; Path=/"})
        if path == "/api/kill-switch":
            return self._json(api.set_kill_switch(bool(self._body().get("on"))))
        if path == "/api/test-alert":
            try: return self._json(api.test_alert())
            except Exception as e: return self._json({"error": str(e)}, 500)
        self._json({"error": "not found"}, 404)

    def do_GET(self):
        u = urlparse(self.path); qs = {k: v[0] for k, v in parse_qs(u.query).items()}
        if u.path not in PUBLIC and not self._authed():
            return self._deny(u.path)
        routes = {"/api/health": lambda: api.health(), "/api/price": lambda: api.price(),
                  "/api/candles": lambda: api.candles(qs.get("tf", "M15"), qs.get("limit", 300)),
                  "/api/signals": lambda: api.signals(), "/api/stats": lambda: api.stats(),
                  "/api/events": lambda: api.events(qs.get("hours", 24)),
                  "/api/analysis": lambda: api.analysis(), "/api/performance": lambda: api.performance(),
                  "/api/dashboard": lambda: api.dashboard_bundle(qs.get("tf", "M15"))}
        if u.path in routes:
            try: return self._json(routes[u.path]())
            except Exception as e: return self._json({"error": str(e)}, 500)
        rel = {"/": "index.html", "": "index.html", "/login": "login.html"}.get(u.path, u.path.lstrip("/"))
        f = (STATIC / rel).resolve()
        if STATIC in f.parents and f.is_file():
            ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
            extra = {"Service-Worker-Allowed": "/"} if f.name == "sw.js" else None
            return self._send(200, f.read_bytes(), ctype, extra)
        self._send(404, b"Not found", "text/plain")

def start(port=8000, tries=10, host=None):
    """Binds the first free port from `port`. Returns (server, port).
    Refuses to listen beyond this computer unless a password is set."""
    host = host or config.DASH_HOST
    if not is_local(host) and len(config.DASH_PASSWORD) < 8:
        raise RuntimeError("DASH_HOST allows access from other devices, so set DASH_PASSWORD (8+ characters) in .env first.")
    for p in range(port, port + tries):
        try:
            srv = ThreadingHTTPServer((host, p), Handler)
            threading.Thread(target=srv.serve_forever, daemon=True, name="web").start()
            return srv, p
        except OSError:
            continue
    raise RuntimeError(f"Ports {port}-{port + tries - 1} are all busy. Close other programs and retry.")
