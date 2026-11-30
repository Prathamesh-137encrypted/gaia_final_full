"""End-to-end HTTP check: app-style client -> BACKEND (:8000) -> AGENTS (:8010) -> read-only DB views.
No local LLM runs on this machine, so chat must report 'unavailable' truthfully instead of inventing an answer."""
import json
import os
import sys
import time
import httpx

B = os.environ.get("GAIA_BACKEND_URL", "http://127.0.0.1:8000")
A = os.environ.get("GAIA_AGENTS_URL", "http://127.0.0.1:8010")
KEY = os.environ.get("GAIA_SERVICE_KEY", "integration-test-key")
res = []


def check(name, ok, detail=""):
    res.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + (f"  -- {detail}" if detail else ""))


c = httpx.Client(timeout=300)

# ---- agents service on its own
r = c.get(f"{A}/health"); check("agents /health open", r.status_code == 200, r.text[:60])
r = c.get(f"{A}/capabilities"); check("agents /capabilities without key -> 401", r.status_code == 401)
r = c.get(f"{A}/capabilities", headers={"Authorization": f"Bearer {KEY}"})
cap = r.json() if r.status_code == 200 else {}
check("agents /capabilities with key", r.status_code == 200, f"status={cap.get('status')} farm_db={cap.get('farm_db')} telemetry_sql={cap.get('telemetry_sql')}")
check("agents report farm DB connected + telemetry SQL ready", bool(cap.get("farm_db", {}).get("connected")) and bool(cap.get("telemetry_sql")))
check("agents report the (absent) local LLM honestly as unavailable", cap.get("llm", {}).get("primary", {}).get("available") is False, json.dumps(cap.get("llm", {}).get("primary")))
check("agents report translation honestly (no provider configured)", cap.get("translation", {}).get("available") in (False, None), json.dumps(cap.get("translation")))

# ---- backend: login as the seeded demo farmer
r = c.post(f"{B}/api/v1/auth/login", json={"identifier": "demo", "password": "demo1234"})
check("backend login (username + password)", r.status_code == 200, f"{r.status_code}")
tok = r.json().get("access_token", "") if r.status_code == 200 else ""
H = {"Authorization": f"Bearer {tok}"}
r = c.post(f"{B}/api/v1/auth/login", json={"identifier": "+919999999999", "password": "wrong-password"})
check("wrong credentials -> generic 401", r.status_code == 401, r.text[:80])
r = c.get(f"{B}/api/v1/me", headers=H); me = r.json() if r.status_code == 200 else {}
check("GET /me returns profile + farm", r.status_code == 200 and "farm" in me, f"user={me.get('user', {}).get('username')} lang={me.get('user', {}).get('language')}")
r = c.get(f"{B}/api/v1/home", headers=H); home = r.json() if r.status_code == 200 else {}
check("GET /home returns tiles", r.status_code == 200 and len(home.get("tiles", [])) >= 3, f"{len(home.get('tiles', []))} tiles: " + ", ".join(t["sensor"] for t in home.get("tiles", [])))
r = c.get(f"{B}/api/v1/sensors/humidity/series", params={"range": "last_days:7"}, headers=H); s = r.json() if r.status_code == 200 else {}
check("GET /sensors/humidity/series", r.status_code == 200 and s.get("points"), f"{len(s.get('points', []))} points, stats={s.get('stats')}")
r = c.get(f"{B}/api/v1/rover/status", headers=H); rs = r.json() if r.status_code == 200 else {}
check("GET /rover/status (+ control block present as null/dict)", r.status_code == 200 and "control" in rs, f"online={rs.get('online')} control={rs.get('control')}")

# ---- backend capabilities merge: backend + agents readiness
r = c.get(f"{B}/api/v1/capabilities", headers=H); bc = r.json() if r.status_code == 200 else {}
check("backend /capabilities merges agents readiness", r.status_code == 200 and "agents" in json.dumps(bc).lower(), json.dumps(bc)[:200])

# ---- embedding endpoint contract (service key)
r = c.post(f"{B}/internal/v1/embed", json={"texts": ["soil moisture today"], "kind": "query"})
check("backend /internal/v1/embed without key -> 401/403", r.status_code in (401, 403))
r = c.post(f"{B}/internal/v1/embed", json={"texts": ["soil moisture today"], "kind": "query"}, headers={"Authorization": f"Bearer {KEY}"})
e = r.json() if r.status_code == 200 else {}
check("backend /internal/v1/embed with key -> 768-d vector", r.status_code == 200 and e.get("dim") == 768 and len(e["embeddings"][0]) == 768, f"model={e.get('model')}")

# ---- chat through backend -> agents (no LLM here): must be an honest unavailable, never an invented answer
t0 = time.time()
r = c.post(f"{B}/api/v1/chat", json={"message": "What was my average humidity yesterday?"}, headers=H)
body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
print("     chat HTTP", r.status_code, f"{time.time() - t0:.1f}s", json.dumps(body)[:300])
honest = r.status_code in (200, 502, 503) and (body.get("status") in ("unavailable", "error") or "unreachable" in json.dumps(body).lower() or body.get("detail"))
no_invented = "65.8" not in json.dumps(body) and not body.get("observations")
check("chat via backend->agents reports unavailable honestly (no LLM running)", bool(honest), f"status={body.get('status')} reason={body.get('reason')}")
check("no numbers were invented in the unavailable reply", no_invented)

# ---- admin
r = c.post(f"{B}/api/v1/admin/login", json={"username": "admin", "password": "nope"}); check("admin login wrong password -> 401", r.status_code == 401)
r = c.post(f"{B}/api/v1/admin/login", json={"username": "admin", "password": "adminpass"}); check("admin login ok", r.status_code == 200)
at = r.json().get("admin_token", "") if r.status_code == 200 else ""
r = c.get(f"{B}/api/v1/admin/overview", headers={"Authorization": f"Bearer {at}"}); check("admin overview", r.status_code == 200, r.text[:100])
r = c.get(f"{B}/api/v1/admin/overview", headers=H); check("farmer token cannot open the admin API", r.status_code in (401, 403), str(r.status_code))

# ---- sign-up -> admin send-otp -> verify -> complete (the admin-approved OTP flow, no SMS actually sent)
phone = "+9198" + str(int(time.time()))[-8:]
r = c.post(f"{B}/api/v1/auth/signup-request", json={"name": "Integration Farmer", "phone": phone, "language": "mr"})
rid = r.json().get("request_id") if r.status_code in (200, 201) else None
check("sign-up request created (pending)", rid is not None, f"{r.status_code} {r.text[:80]}")
AH = {"Authorization": f"Bearer {at}"}
r = c.post(f"{B}/api/v1/admin/requests/{rid}/send-otp", headers=AH); so = r.json() if r.status_code == 200 else {}
check("admin Send OTP returns otp + static message", r.status_code == 200 and so.get("otp") and so.get("phone") == phone, so.get("message", "")[:70])
r = c.post(f"{B}/api/v1/auth/verify-otp", json={"request_id": rid, "otp": "000000" if so.get("otp") != "000000" else "111111"}); check("wrong OTP rejected", r.status_code in (400, 401, 422), str(r.status_code))
r = c.post(f"{B}/api/v1/auth/verify-otp", json={"request_id": rid, "otp": so.get("otp")}); st = r.json().get("setup_token") if r.status_code == 200 else None
check("correct OTP -> setup_token", bool(st))
uname = "farmer" + str(int(time.time()))[-5:]
r = c.post(f"{B}/api/v1/auth/complete", json={"setup_token": st, "username": uname, "password": "S3cure-pass!"}); cj = r.json() if r.status_code == 200 else {}
check("complete sign-up -> tokens + user, language kept", bool(cj.get("access_token")) and cj.get("user", {}).get("language") == "mr", f"user={cj.get('user', {}).get('username')}")
r = c.post(f"{B}/api/v1/auth/login", json={"identifier": phone, "password": "S3cure-pass!"}); check("new farmer can log in with PHONE + password", r.status_code == 200)
r = c.post(f"{B}/api/v1/auth/login", json={"identifier": uname, "password": "S3cure-pass!"}); check("new farmer can log in with USERNAME + password", r.status_code == 200)

print(f"\n{sum(res)}/{len(res)} checks passed")
sys.exit(0 if all(res) else 1)

