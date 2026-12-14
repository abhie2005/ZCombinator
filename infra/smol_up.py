"""Deploy Continuum to one Smol Cloud microVM (SPEC §21). Runs on the LAPTOP (needs SMOL_CLOUD_TOKEN).

Modes
  --mode bootstrap  (default) boot python:3.12-slim, upload the COMMITTED code (git archive HEAD — so no
                    secret file can ride along), pip install, start uvicorn as a background job.
                    Needs neither Docker nor a registry.
  --mode image      boot $CONTINUUM_IMAGE (build/push it first: make -f infra/Makefile image).
  --down            delete the machine.

API keys go in as Smol *credentials*: the VM only ever sees a placeholder and the host swaps the real
value into HTTPS headers to the listed hosts. Exception: PHOTON_API_KEY goes in as plain VM env, because
the Photon Socket.IO connection may not get that substitution. This script never prints a secret value.
"""
from __future__ import annotations

import argparse
import io
import os
import shlex
import subprocess
import sys
import tarfile
import time
from pathlib import Path

import httpx
from smol import ConnectOptions, CredentialSpec, ExecOptions, Machine, MachineConfig, PortSpec, ResourceSpec

ROOT = Path(__file__).resolve().parent.parent
NAME = "continuum"
PORT = 8000
DATA_DIR = "/var/lib/continuum"

# [CRED] keys -> (credential name, hosts)
CREDS = {
    "OPENAI_API_KEY": ("openai", ["api.openai.com"]),
    "NOTTE_API_KEY": ("notte", ["api.notte.cc"]),
    "TRACEROOT_API_KEY": ("traceroot", ["app.traceroot.ai"]),
    "PRIMITIVE_API_KEY": ("primitive", ["api.primitive.dev"]),
}
# [VM] plain env (config, or secrets used only by the app itself)
VM_ENV_KEYS = [
    "CONTINUUM_MODEL_SMART", "CONTINUUM_MODEL_FAST", "NOTTE_VAULT_ID", "NOTTE_MAX_CONCURRENT_SESSIONS",
    "TRACEROOT_HOST_URL", "TRACEROOT_PROJECT_ID", "PHOTON_PROJECT_ID", "CONTINUUM_OWNER_HANDLES",
    "PRIMITIVE_WEBHOOK_SECRET", "PRIMITIVE_AGENT_ADDRESS", "CONTINUUM_UI_PASSWORD", "CONTINUUM_SESSION_SECRET",
    "CONTINUUM_PUBLIC_BASE_URL", "CONTINUUM_VERTICAL", "CONTINUUM_TARGET_BASE_URL", "BAYLINE_BASE_URL",
    # travel agent + channels
    "CONTINUUM_TZ", "CONTINUUM_OWNER_NAME", "CONTINUUM_FRIEND_NAME", "CONTINUUM_FRIEND_HANDLE",
    "CONTINUUM_TRAVEL_BROWSE", "CONTINUUM_TRAVEL_WORKER_MODEL", "CONTINUUM_IMESSAGE_HANDLE",
    "CONTINUUM_SMS_HANDLE", "CONTINUUM_WHATSAPP_HANDLE", "CONTINUUM_TELEGRAM_HANDLE", "CONTINUUM_EMAIL_ADDRESS",
    # not a Smol credential: Socket.IO may bypass the host-side substitution
    "PHOTON_API_KEY",
]


def load_env() -> dict[str, str]:
    env: dict[str, str] = {}
    p = ROOT / ".env"
    if p.exists():
        for line in p.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip()
    env.update({k: v for k, v in os.environ.items() if k in env or k.startswith(("SMOL_", "CONTINUUM_"))})
    return env


def calendar_source(env: dict[str, str]) -> tuple[str, bytes | None]:
    """CONTINUUM_CALENDAR_ICS -> (value for the VM, file bytes to upload or None)."""
    src = env.get("CONTINUUM_CALENDAR_ICS", "").strip().strip("\"'")
    if not src or src.startswith("https://"):
        return src, None
    path = ROOT / Path(src).expanduser()  # an absolute src wins over ROOT
    if not path.is_file():
        sys.exit("CONTINUUM_CALENDAR_ICS is neither an https URL nor a readable local file")
    return f"{DATA_DIR}/calendar/owner.ics", path.read_bytes()


def conn(env: dict[str, str]) -> ConnectOptions:
    tok = env.get("SMOL_CLOUD_TOKEN")
    if not tok:
        sys.exit("SMOL_CLOUD_TOKEN missing")
    return ConnectOptions(target="cloud", base_url=env.get("SMOL_CLOUD_URL", "https://api.smolmachines.com"), api_key=tok)


def find(c: ConnectOptions) -> Machine | None:
    for s in Machine.list(c, labels={"app": NAME}):
        mid = getattr(s, "id", None) or getattr(s, "name", None)
        if mid:
            return Machine.connect(mid, c)
    return None


def code_tarball() -> bytes:
    """git archive HEAD (committed files only) + requirements.txt exported from uv.lock."""
    req = subprocess.run(["uv", "export", "--no-dev", "--frozen", "--no-hashes", "--no-emit-project"],
                         cwd=ROOT, capture_output=True, text=True, check=True).stdout
    arch = subprocess.run(["git", "archive", "--format=tar", "HEAD"], cwd=ROOT, capture_output=True, check=True).stdout
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as out:
        with tarfile.open(fileobj=io.BytesIO(arch), mode="r:") as src:
            for m in src.getmembers():
                if m.name in ("SPEC.md", ".env") or m.name.startswith((".data/", ".env.")) and m.name != ".env.example":
                    sys.exit(f"refusing to ship {m.name}")
                out.addfile(m, src.extractfile(m) if m.isfile() else None)
        data = req.encode()
        ti = tarfile.TarInfo("requirements.txt")
        ti.size = len(data)
        out.addfile(ti, io.BytesIO(data))
    return buf.getvalue()


def sh(m: Machine, cmd: str, timeout: float = 900) -> str:
    r = m.exec(["sh", "-lc", cmd], ExecOptions(timeout=timeout))
    code = getattr(r, "exit_code", getattr(r, "code", 0))
    out = (getattr(r, "stdout", "") or "") + (getattr(r, "stderr", "") or "")
    if code not in (0, None):
        raise RuntimeError(f"exec failed ({code}): {cmd}\n{out[-2000:]}")
    return out


def make_public(env: dict[str, str], m: Machine) -> str | None:
    url = m.url()  # a named URL can exist while still behind the smolmachines login; always publish
    base = env.get("SMOL_CLOUD_URL", "https://api.smolmachines.com")
    h = {"Authorization": f"Bearer {env['SMOL_CLOUD_TOKEN']}"}
    for body in ({"name": NAME}, {"name": f"{NAME}-zc"}, {}):
        r = httpx.post(f"{base}/v1/machines/{m.id}/public", headers=h, json=body, timeout=30)
        if r.status_code < 300:
            return (r.json() or {}).get("url") or url or m.url()
    try:
        return m.share().url
    except Exception:
        return None


def up(mode: str, recreate: bool) -> None:
    env = load_env()
    c = conn(env)
    existing = find(c)
    if existing and recreate:
        print(f"deleting existing machine {existing.id}")
        existing.delete()
        existing = None
    creds = [CredentialSpec(name=n, env_var=k, hosts=hosts, value=env[k]) for k, (n, hosts) in CREDS.items() if env.get(k)]
    vm_env = {k: env[k] for k in VM_ENV_KEYS if env.get(k)}
    vm_env.update({"CONTINUUM_BROWSER": "notte", "CONTINUUM_DATA_DIR": DATA_DIR,
                   "CONTINUUM_SITE_VAULT_PATH": f"{DATA_DIR}/site_vault.json", "PYTHONUNBUFFERED": "1"})
    calendar, ics = calendar_source(env)
    if calendar:
        vm_env["CONTINUUM_CALENDAR_ICS"] = calendar
    image = env.get("CONTINUUM_IMAGE", "ghcr.io/0xaysh/continuum:latest") if mode == "image" else "python:3.12-slim"
    if existing:
        m = existing
        print(f"reusing machine {m.id} ({m.state()})")
        if m.state() != "running":
            m.start()
        m.set_env(vm_env)
        m.set_credentials(creds)
    else:
        cfg = MachineConfig(
            name=NAME, image=image, labels={"app": NAME}, ports=[PortSpec(host=PORT, guest=PORT)],
            resources=ResourceSpec(cpus=2, memory_mb=2048, storage_gb=8), network=True, env=vm_env,
            credentials=creds, ready_timeout_seconds=300, wait_for_ports=(mode == "image"),
        )
        print(f"creating machine from {image} …")
        m = Machine.create(cfg, c)
        print(f"machine {m.id} state={m.state()}")
    if ics is not None:
        sh(m, f"mkdir -p {DATA_DIR}/calendar")
        m.write_file(calendar, ics)
        print("calendar file uploaded")
    if mode == "bootstrap":
        t0 = time.time()
        blob = code_tarball()
        # Playwright's bundled Node driver (used over Notte CDP) needs libatomic, absent from python:3.12-slim.
        # procps: the slim image has no ps/pkill, so without it the restart below silently keeps the OLD server.
        sh(m, "command -v apt-get >/dev/null && ( (dpkg -s libatomic1 && dpkg -s procps) >/dev/null 2>&1 || "
              "(apt-get update -qq && apt-get install -y -qq --no-install-recommends libatomic1 procps >/dev/null))", 600)
        sh(m, "mkdir -p /app /var/lib/continuum && rm -rf /app/continuum /app/verticals")
        m.write_file("/app/code.tgz", blob)
        sh(m, "cd /app && tar xzf code.tgz && pip install -q --root-user-action=ignore -r requirements.txt "
              "&& pip install -q --root-user-action=ignore --no-deps .", timeout=900)
        print(f"code installed in {time.time() - t0:.0f}s")
        sh(m, "pkill -f '[u]vicorn continuum[.]main'; for i in $(seq 1 20); do pgrep -f '[u]vicorn continuum[.]main' >/dev/null || break; sleep 0.5; done; "
              "pgrep -f '[u]vicorn continuum[.]main' >/dev/null && pkill -9 -f '[u]vicorn continuum[.]main'; true")
        rev = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
        env_prefix = " ".join(f"{k}={shlex.quote(v)}" for k, v in vm_env.items())
        m.exec(["sh", "-lc", f"cd /app && {env_prefix} nohup python -m uvicorn continuum.main:app --host 0.0.0.0 "
                f"--port {PORT} --proxy-headers --forwarded-allow-ips='*' > /var/lib/continuum/server.log 2>&1 &"],
               ExecOptions(background=True, timeout=30))
        for _ in range(60):
            try:
                if '"authed"' in sh(m, f"python -c \"import urllib.request;print(urllib.request.urlopen('http://127.0.0.1:{PORT}/api/me').read().decode())\"", 30):
                    break
            except Exception:
                time.sleep(2)
        else:
            print(sh(m, "tail -50 /var/lib/continuum/server.log"))
            sys.exit("server did not come up")
        time.sleep(1)
        log_tail = sh(m, "tail -30 /var/lib/continuum/server.log; echo; pgrep -fc '[u]vicorn continuum[.]main' || true")
        if "address already in use" in log_tail.lower() or "Application startup complete" not in log_tail:
            print(log_tail)
            sys.exit("restart failed: the previous server is still serving the old code")
        sh(m, f"echo {rev} > /var/lib/continuum/build.txt")
        print(f"serving commit {rev} (server processes: {log_tail.strip().splitlines()[-1]})")
    url = make_public(env, m)
    print(f"PUBLIC URL: {url}")
    # AC15: the VM must see a placeholder, never the real key. Never print the value itself.
    seen = sh(m, "printenv OPENAI_API_KEY || true").strip()
    real = env.get("OPENAI_API_KEY", "")
    print("AC15 OPENAI_API_KEY inside VM:", "REAL KEY VISIBLE (bad)" if real and seen == real else f"placeholder ({len(seen)} chars)")
    if url:
        try:
            r = httpx.get(url.rstrip("/") + "/api/me", timeout=30)
            print("public /api/me ->", r.status_code)
        except Exception as e:
            print("public check failed:", e)


def down() -> None:
    env = load_env()
    m = find(conn(env))
    if m:
        m.delete()
        print(f"deleted {m.id}")
    else:
        print("no machine")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["bootstrap", "image"], default="bootstrap")
    ap.add_argument("--recreate", action="store_true")
    ap.add_argument("--down", action="store_true")
    a = ap.parse_args()
    down() if a.down else up(a.mode, a.recreate)
