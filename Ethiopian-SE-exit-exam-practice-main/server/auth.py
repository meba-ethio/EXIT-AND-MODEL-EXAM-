"""Student accounts: register, login, password reset."""
import hashlib, hmac, os, re, secrets, smtplib, threading, time
from email.message import EmailMessage
import json
from paywall import STORE

DB = STORE / "users.json"
LOCK = threading.RLock()

def _read():
    return json.loads(DB.read_text(encoding="utf-8")) if DB.exists() else {}

def _write(users):
    STORE.mkdir(parents=True, exist_ok=True)
    tmp = DB.with_suffix(".tmp")
    tmp.write_text(json.dumps(users, ensure_ascii=False), encoding="utf-8")
    tmp.replace(DB)

def _hash(text, salt):
    return hashlib.pbkdf2_hmac("sha256", text.encode(), bytes.fromhex(salt), 200_000).hex()

def _sha(text):
    return hashlib.sha256(text.encode()).hexdigest()

def _set_password(u, password):
    if len(password) < 8:
        raise ValueError("Password ቢያንስ 8 ፊደል/ቁጥር ይሁን")
    u["salt"] = secrets.token_hex(16)
    u["hash"] = _hash(password, u["salt"])

def _session(u):
    token = secrets.token_urlsafe(24)
    u["sessions"] = [_sha(token)]  # one device: a new login ends the old one
    return token

def user_for(token):
    if token:
        h = _sha(token)
        for email, u in _read().items():
            if h in u.get("sessions", []):
                return {"email": email, "name": u["name"]}
    return None

def _email(p):
    return str(p.get("email", "")).strip().lower()[:120]

def register(p):
    email, name = _email(p), str(p.get("name", "")).strip()[:80]
    if not name or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        raise ValueError("ስም እና ትክክለኛ email ያስገቡ")
    if p.get("se") != "yes":
        raise ValueError("ለ Software Engineering ተማሪዎች ብቻ ነው")
    with LOCK:
        users = _read()
        if email in users:
            raise ValueError("ይህ email ተመዝግቧል፣ Login ያድርጉ")
        u = users[email] = {"name": name}
        _set_password(u, str(p.get("password", "")))
        token = _session(u)
        _write(users)
    return token

def login(p):
    with LOCK:
        users = _read()
        u = users.get(_email(p))
        if u and u.get("locked_until", 0) > time.time():
            raise ValueError("ብዙ ሙከራ አድርገዋል፣ ከ15 ደቂቃ በኋላ ይሞክሩ")
        if not u or not hmac.compare_digest(u["hash"], _hash(str(p.get("password", "")), u["salt"])):
            if u:
                u["fails"] = u.get("fails", 0) + 1
                if u["fails"] >= 5:
                    u.update(fails=0, locked_until=time.time() + 900)
                _write(users)
            raise ValueError("Email ወይም password ተሳስቷል")
        u["fails"] = 0
        token = _session(u)
        _write(users)
    return token

def new_code(email, minutes):
    with LOCK:
        users = _read()
        u = users.get(email)
        if not u:
            return None
        code = f"{secrets.randbelow(10**6):06d}"
        u["reset"] = {"code": _sha(code), "expires": time.time() + minutes * 60, "tries": 0, "sent": time.time()}
        _write(users)
    return code

def _send_mail(to, code):
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = "Password reset code", os.environ["SMTP_USER"], to
    msg.set_content(f"Your reset code is {code}. It expires in 15 minutes.")
    with smtplib.SMTP_SSL(os.environ.get("SMTP_HOST", "smtp.gmail.com"), 465, timeout=15) as s:
        s.login(os.environ["SMTP_USER"], os.environ["SMTP_PASS"])
        s.send_message(msg)

def forgot(p):
    if not os.environ.get("SMTP_USER") or not os.environ.get("SMTP_PASS"):
        return "Admin ጋር ደውለው reset code ይቀበሉ"
    email = _email(p)
    u = _read().get(email)
    if u and time.time() - u.get("reset", {}).get("sent", 0) > 60:
        try:
            _send_mail(email, new_code(email, 15))
        except Exception as e:
            print("Email failed:", e, flush=True)
    return "Email ከተመዘገበ code ይላካል። Inbox/Spam ይዩ። ካልደረሰ Admin ን ያነጋግሩ"

def reset(p):
    with LOCK:
        users = _read()
        u = users.get(_email(p))
        r = (u or {}).get("reset")
        if not r or r["expires"] < time.time() or r["tries"] >= 5:
            raise ValueError("Code አይሰራም፣ አዲስ ይጠይቁ")
        if not hmac.compare_digest(r["code"], _sha(str(p.get("code", "")).strip())):
            r["tries"] += 1
            _write(users)
            raise ValueError("Code ተሳስቷል")
        _set_password(u, str(p.get("password", "")))
        u.pop("reset")
        u.update(sessions=[], fails=0, locked_until=0)
        token = _session(u)
        _write(users)
    return token
