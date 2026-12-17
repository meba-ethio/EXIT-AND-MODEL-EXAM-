"""Practice app server: static files + offline explanations API."""

import json
import os
from http.server import SimpleHTTPRequestHandler
from pathlib import Path
from socketserver import ThreadingTCPServer
from urllib.parse import unquote
import paywall
import auth

ROOT = Path(__file__).resolve().parent.parent
PUBLIC = ROOT / "public"
CATALOG = ROOT / "data" / "catalog.json"
PORT = int(os.environ.get("PORT", "8081"))

_deep_cache: dict[str, tuple[float, dict]] = {}


def load_catalog() -> dict:
    if CATALOG.exists():
        return json.loads(CATALOG.read_text(encoding="utf-8"))
    return {"exams": []}


def _read_deep_file(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    mtime = path.stat().st_mtime
    return mtime, data


def load_deep(exam_id: str = "2015") -> dict:
    for exam in load_catalog().get("exams", []):
        if exam["id"] == exam_id:
            path = ROOT / exam["deepPath"]
            if path.exists():
                mtime, data = _read_deep_file(path)
                cached = _deep_cache.get(exam_id)
                if cached and cached[0] == mtime:
                    return cached[1]
                _deep_cache[exam_id] = (mtime, data)
                return data
    legacy = ROOT / "data" / "deep_explanations.json"
    if legacy.exists():
        mtime, data = _read_deep_file(legacy)
        cached = _deep_cache.get(exam_id)
        if cached and cached[0] == mtime:
            return cached[1]
        _deep_cache[exam_id] = (mtime, data)
        return data
    return {}


def offline_explain(payload: dict, deep: dict) -> dict:
    exam_num = str(payload.get("examNumber", ""))
    if exam_num in deep:
        entry = deep[exam_num]
        return {
            "overview": entry.get("overview", ""),
            "options": entry.get("options", {}),
            "studyTip": entry.get("studyTip", ""),
            "source": "offline-deep",
        }

    q = payload["question"]
    answer = payload["answer"]
    opts = {o["key"]: o["text"] for o in payload["options"]}
    topic = payload.get("topic", "General")

    options_out = {}
    for key, text in opts.items():
        if key == answer:
            options_out[key] = (
                f"CORRECT — {text}\n\n"
                f"This matches what the question asks in {topic}. "
                f"It is the standard answer taught in software engineering exit exam preparation."
            )
        else:
            options_out[key] = (
                f"INCORRECT — {text}\n\n"
                f"This is a distractor. It may relate to {topic} but does not satisfy this question. "
                f"Compare with option {answer}."
            )

    return {
        "overview": (
            f"This {topic} question tests a specific definition or rule. "
            f"The correct answer is {answer}: {opts.get(answer, '')}."
        ),
        "options": options_out,
        "studyTip": f"Review {topic} notes and practice similar MCQs.",
        "source": "offline-fallback",
    }


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(PUBLIC), **kwargs)

    def end_headers(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Access-Token, X-Admin-Code")
        if self.path.endswith(".json"):
            self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
        super().end_headers()

    def do_OPTIONS(self):
        self.send_response(204)
        self.end_headers()

    def _send(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _unlocked(self):
        user = self._user()
        return bool(user) and paywall.status(user["email"]) == "approved"

    def _user(self):
        return auth.user_for(self.headers.get("X-Access-Token"))

    def do_POST(self):
        try:
            length = int(self.headers.get("Content-Length", 0))
            if not 0 < length <= 7_500_000:
                return self._send({"error": "ፋይሉ በጣም ትልቅ ነው"}, 413)
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
            if self.path in ("/api/register", "/api/login", "/api/reset"):
                return self._send({"token": getattr(auth, self.path[5:])(payload)})
            if self.path == "/api/admin/login":
                return self._send({"token": paywall.admin_login(payload)})
            if self.path == "/api/forgot":
                return self._send({"message": auth.forgot(payload)})
            if self.path == "/api/admin/reset-code":
                if not paywall.is_admin(self.headers.get("X-Admin-Code")):
                    return self._send({"error": "login"}, 401)
                code = auth.new_code(auth._email(payload), 60)
                return self._send({"code": code}) if code else self._send({"error": "email አልተገኘም"}, 404)
            if self.path in ("/api/admin/approve", "/api/admin/reject"):
                if not paywall.is_admin(self.headers.get("X-Admin-Code")):
                    return self._send({"error": "login"}, 401)
                paywall.set_status(payload.get("id"), "approved" if self.path.endswith("approve") else "rejected")
                return self._send({"ok": True})
            if not self._user():
                return self._send({"error": "login"}, 401)
            if self.path == "/api/payment":
                paywall.submit(payload, self._user()["email"])
                return self._send({"ok": True})
        except ValueError as e:
            return self._send({"error": str(e)}, 400)
        if self.path != "/api/explain":
            return self._send({"error": "not found"}, 404)
        if not self._unlocked() and not (str(payload.get("examId")) == paywall.FREE_EXAM
                                         and str(payload.get("examNumber")) in paywall.free_numbers()):
            return self._send({"error": "locked"}, 403)

        try:
            exam_id = payload.get("examId", "2015")
            deep = load_deep(exam_id)
            result = offline_explain(payload, deep)
            body = json.dumps(result, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except Exception as e:
            self._json_error(500, str(e))

    def do_HEAD(self):
        self.send_error(405)

    def do_GET(self):
        path = unquote(self.path.split("?", 1)[0])
        if path.startswith("/data/"):
            if not self._user():
                return self._send({"error": "login"}, 401)
            d = paywall.data_file(path[1:], self._unlocked())
            if d is None:
                return self._send({"error": "not found"}, 404)
            return self._send({"error": "locked"}, 403) if d == "locked" else self._send(d)
        if path == "/api/me":
            user = self._user()
            if not user:
                return self._send({"error": "login"}, 401)
            return self._send({**user, "status": paywall.status(user["email"])})
        if path.startswith("/api/admin/"):
            if not paywall.is_admin(self.headers.get("X-Admin-Code")):
                return self._send({"error": "login"}, 401)
            rows = paywall._read()
            if path == "/api/admin/requests":
                return self._send(rows)
            row = next((r for r in rows if path == "/api/admin/receipt/" + r["id"]), None)
            if not row:
                return self._send({"error": "not found"}, 404)
            body = (paywall.RECEIPTS / row["file_name"]).read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", self.guess_type(row["file_name"]))
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            return self.wfile.write(body)
        if path == "/admin":
            self.path = "/admin.html"
        if self.path == "/api/health":
            catalog = load_catalog()
            deep_counts = {e["id"]: len(load_deep(e["id"])) for e in catalog.get("exams", [])}
            body = json.dumps({
                "ok": True,
                "exams": catalog.get("exams", []),
                "deepCounts": deep_counts,
            }).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        super().do_GET()

    def _json_error(self, code, message):
        body = json.dumps({"error": message}).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        first = args[0] if args else ""
        if isinstance(first, str) and "/api/" in first:
            super().log_message(fmt, *args)


def main():
    catalog = load_catalog()
    with ThreadingTCPServer(("", PORT), Handler) as httpd:
        print(f"Practice app: http://localhost:{PORT}")
        print(f"Admin page: /admin   (login: {paywall.ADMIN_EMAIL or "ADMIN_EMAIL not set"})", flush=True)
        for e in catalog.get("exams", []):
            print(f"  - {e['id']}: {e['title']} ({len(load_deep(e['id']))} deep explanations)")
        httpd.serve_forever()


if __name__ == "__main__":
    main()
