#!/usr/bin/env python3
"""Real end-to-end run: real PostgreSQL + real backend + BUILT frontend + REAL Firefox (Selenium).

Starts everything itself, drives the UI like a person, and stops everything. Nothing is mocked.
What it checks:
  * login through the UI, and the 401/redirect behaviour of a protected page before login
  * every routable page loads without the error boundary, and passes axe-core INCLUDING colour contrast
    (a real layout engine, unlike the jsdom unit tests)
  * workflows: data analysis (+ optional AI explanation via real Ollama), website builder (draft + real Vite build),
    assistant chat streaming from real Ollama, local Piper read-aloud, plugin marketplace + agent-tools pages
Requires: PostgreSQL, Node, a built frontend (npm run build), Firefox + geckodriver, `pip install selenium`.
Optional: Ollama (--ollama-model), local voice engines, website toolchain - each missing piece is reported as SKIPPED.

  python e2e/run_e2e.py --firefox /path/firefox --geckodriver /path/geckodriver [--ollama-model lg-tiny]
Exit code 0 only if there are no FAILED steps.
"""
from __future__ import annotations

import argparse
import json
import os
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import socket
import urllib.parse
import urllib.request
from pathlib import Path

IS_WINDOWS = os.name == "nt"

ROOT = Path(__file__).resolve().parent.parent
BACKEND, FRONTEND = ROOT / "backend", ROOT / "frontend"
API, WEB = "http://localhost:8000", "http://localhost:5173"
ADMIN_USER, ADMIN_PW = "e2eadmin", "E2e-Admin-Passw0rd!x"

PUBLIC = ["/login", "/register", "/forgot-password"]
PROTECTED = ["/", "/dashboard", "/tasks", "/upload", "/search", "/analysis", "/assistant", "/chat", "/timeline", "/heatmap",
             "/knowledge-base", "/repositories", "/coding-projects", "/workspaces", "/reports", "/comms", "/system-health",
             "/infrastructure", "/marketplace", "/data-analysis", "/website-builder", "/agent-tools", "/audit-log", "/architecture",
             "/about", "/team", "/settings", "/edit-profile", "/change-password"]

results: list[dict] = []
meta: dict = {}


def record(name: str, status: str, detail: str = "") -> None:
    results.append({"name": name, "status": status, "detail": detail})
    print(f"[{status:7}] {name}" + (f" - {detail}" if detail else ""), flush=True)


def wait_http(url: str, timeout: int = 60) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        try:
            with urllib.request.urlopen(url, timeout=3) as r:
                if r.status < 500:
                    return True
        except Exception:
            time.sleep(0.5)
    return False


def port_open(port: int) -> bool:
    for host in ("127.0.0.1", "::1"):
        try:
            with socket.create_connection((host, port), timeout=0.5):
                return True
        except OSError:
            continue
    return False


def find_firefox() -> str:
    """Firefox binary: PATH first, then the standard install locations (Windows installs are usually not on PATH)."""
    found = shutil.which("firefox")
    if found:
        return found
    for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"), os.environ.get("LOCALAPPDATA")):
        if base and (Path(base) / "Mozilla Firefox" / "firefox.exe").is_file():
            return str(Path(base) / "Mozilla Firefox" / "firefox.exe")
    return ""


def kill_tree(p: subprocess.Popen) -> None:
    """Terminate a started server AND its children (Vite/uvicorn workers). os.killpg does not exist on Windows."""
    if p.poll() is not None:
        return
    if IS_WINDOWS:
        subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True, timeout=20)
    else:
        try:
            os.killpg(p.pid, signal.SIGTERM)
        except Exception:
            p.terminate()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--firefox", default="", help="path to firefox(.exe); auto-detected if omitted")
    ap.add_argument("--geckodriver", default="", help="path to geckodriver(.exe); if omitted Selenium Manager downloads a matching one")
    ap.add_argument("--ollama-url", default="http://127.0.0.1:11434")
    ap.add_argument("--ollama-model", default="")
    ap.add_argument("--db", default="logguardian_e2e")
    ap.add_argument("--db-password", default="logguardian_dev")
    ap.add_argument("--report", default=str(ROOT / "reports" / "e2e-report.json"))
    a = ap.parse_args()

    import psycopg2
    from selenium import webdriver
    from selenium.common.exceptions import TimeoutException
    from selenium.webdriver.common.by import By
    from selenium.webdriver.firefox.options import Options
    from selenium.webdriver.firefox.service import Service
    from selenium.webdriver.support import expected_conditions as EC
    from selenium.webdriver.support.ui import WebDriverWait

    # ---------- database
    con = psycopg2.connect(host="localhost", user="postgres", password=a.db_password, dbname="postgres")
    con.autocommit = True
    cur = con.cursor()
    cur.execute(f'DROP DATABASE IF EXISTS "{a.db}" WITH (FORCE)')
    cur.execute(f'CREATE DATABASE "{a.db}"')
    con.close()

    work = Path(tempfile.mkdtemp(prefix="lg-e2e-"))
    env = dict(os.environ)
    env.update({
        "ENVIRONMENT": "development", "DATABASE_URL": f"postgresql+psycopg2://postgres:{a.db_password}@localhost:5432/{a.db}",
        "JWT_SECRET": secrets.token_hex(32), "AI_KEY_ENCRYPTION_SECRET": secrets.token_hex(32),
        "INITIAL_ADMIN_USERNAME": ADMIN_USER, "RATE_LIMIT_ENABLED": "false", "UPLOAD_DIR": str(work / "uploads"),
        "SEED_DEMO_DATA_ON_STARTUP": "false", "CORS_ORIGINS": json.dumps([WEB]),
        "OLLAMA_ENABLED": "true" if a.ollama_model else "false", "OLLAMA_BASE_URL": a.ollama_url, "OLLAMA_MODEL": a.ollama_model or "x",
        "AI_CHAT_PROVIDER_ORDER": '["ollama"]', "CHAT_MAX_OUTPUT_TOKENS": "40",
        "LOCAL_STT_MODEL_DIR": str(BACKEND / "data/voice/sherpa-onnx-whisper-tiny.en"),
        "LOCAL_TTS_PIPER_BINARY": str(BACKEND / "data/voice/piper" / ("piper.exe" if IS_WINDOWS else "piper")), "LOCAL_TTS_VOICES_DIR": str(BACKEND / "data/voice/voices"),
        "SITE_TOOLCHAIN_DIR": str(BACKEND / "data/site_toolchain"),
    })
    py = sys.executable
    procs: list[subprocess.Popen] = []

    logs: list = []

    def cleanup():
        for p in procs:
            try:
                kill_tree(p)
            except Exception:
                pass
        for p in procs:
            try:
                p.wait(timeout=15)
            except Exception:
                pass
        for fh in logs:                       # Windows cannot delete a directory that still holds open files
            try:
                fh.close()
            except Exception:
                pass
        time.sleep(1)
        shutil.rmtree(work, ignore_errors=True)

    driver = None
    try:
        r = subprocess.run([py, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, env=env, capture_output=True, text=True)
        record("migrations: alembic upgrade head on a fresh database", "PASSED" if r.returncode == 0 else "FAILED", r.stderr[-300:] if r.returncode else "")
        if r.returncode:
            return 1
        benv = dict(env, ENVIRONMENT="production", ADMIN_BOOTSTRAP_PASSWORD=ADMIN_PW)
        r = subprocess.run([py, "scripts/bootstrap_admin.py"], cwd=BACKEND, env=benv, capture_output=True, text=True)
        record("bootstrap: first administrator created", "PASSED" if r.returncode == 0 else "FAILED", r.stderr[-200:] if r.returncode else "")
        if r.returncode:
            return 1
        for port in (8000, 5173):
            if port_open(port):
                record(f"startup: port {port} is free", "FAILED", "another program (maybe run.ps1) already listens here; run .\\stop.ps1 first")
                return 1
        spawn = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if IS_WINDOWS else {"start_new_session": True}
        be_log, fe_log = open(work / "backend.log", "w"), open(work / "frontend.log", "w")
        logs.extend([be_log, fe_log])
        be = subprocess.Popen([py, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000"], cwd=BACKEND, env=env,
                              stdout=be_log, stderr=subprocess.STDOUT, **spawn)
        procs.append(be)
        node = shutil.which("node")
        vite_js = FRONTEND / "node_modules" / "vite" / "bin" / "vite.js"
        if not node or not vite_js.is_file():
            record("startup: node + frontend/node_modules/vite present", "FAILED", "run npm ci and npm run build in frontend/")
            return 1
        # node runs vite directly: no npx/.cmd shim (not resolvable by Popen on Windows) and no extra wrapper process.
        fe = subprocess.Popen([node, str(vite_js), "preview", "--host", "127.0.0.1", "--port", "5173", "--strictPort"], cwd=FRONTEND,
                              stdout=fe_log, stderr=subprocess.STDOUT, **spawn)
        procs.append(fe)
        up = wait_http("http://127.0.0.1:8000/") and wait_http("http://127.0.0.1:5173/")
        record("startup: backend :8000 and built frontend :5173 respond", "PASSED" if up else "FAILED")
        if not up:
            return 1

        opts = Options()
        opts.add_argument("-headless")
        firefox_bin = a.firefox or find_firefox()
        if not firefox_bin:
            record("browser: Firefox found", "FAILED", "install Firefox (winget install Mozilla.Firefox) or pass --firefox")
            return 1
        opts.binary_location = firefox_bin
        opts.set_preference("media.navigator.streams.fake", True)
        opts.set_preference("media.navigator.permission.disabled", True)
        driver = webdriver.Firefox(options=opts, service=Service(a.geckodriver) if a.geckodriver else Service())
        driver.set_window_size(1366, 900)
        record("browser: real Firefox started", "PASSED", driver.capabilities.get("browserVersion", ""))
        meta["firefox"] = driver.capabilities.get("browserVersion", "")
        meta["firefox_binary"] = firefox_bin
        wait = WebDriverWait(driver, 20)
        axe_src = (FRONTEND / "node_modules/axe-core/axe.min.js").read_text("utf-8")

        def axe_run(label: str, contrast: bool = True):
            driver.execute_script(axe_src)
            res = driver.execute_async_script(
                "const done=arguments[arguments.length-1];axe.run(document,{rules:{region:{enabled:false}}}).then(r=>done(r.violations.map(v=>({id:v.id,impact:v.impact,help:v.help,nodes:v.nodes.slice(0,3).map(n=>n.target.join(' ')+(v.id==='color-contrast'&&n.any[0]&&n.any[0].data?(' ['+n.any[0].data.fgColor+' on '+n.any[0].data.bgColor+' = '+n.any[0].data.contrastRatio+']'):'')),count:v.nodes.length})))).catch(e=>done([{id:'axe-error',impact:'n/a',help:String(e),nodes:[],count:0}]))")
            return res

        def settle(sec=1.2):
            time.sleep(sec)

        # ---------- public pages, anonymous
        driver.get(WEB + "/dashboard")
        settle(2)
        record("auth: anonymous visit to a protected page is redirected to /login", "PASSED" if "/login" in driver.current_url else "FAILED", driver.current_url)
        axe_report: dict[str, list] = {}
        for path in PUBLIC:
            driver.get(WEB + path); settle()
            axe_report[path] = axe_run(path)

        # ---------- login through the UI
        driver.get(WEB + "/login"); settle()
        wait.until(EC.presence_of_element_located((By.ID, "username"))).send_keys(ADMIN_USER)
        driver.find_element(By.ID, "password").send_keys("wrong-password-xx")
        driver.find_element(By.CSS_SELECTOR, "button[type=submit]").click(); settle(1.5)
        bad = "/login" in driver.current_url
        record("auth: wrong password is rejected in the UI", "PASSED" if bad else "FAILED")
        driver.find_element(By.ID, "password").clear()
        driver.find_element(By.ID, "password").send_keys(ADMIN_PW)
        driver.find_element(By.CSS_SELECTOR, "button[type=submit]").click()
        try:
            wait.until(lambda d: "/login" not in d.current_url)
            record("auth: admin login through the UI", "PASSED", driver.current_url)
        except TimeoutException:
            record("auth: admin login through the UI", "FAILED", driver.current_url)
            return 1

        # ---------- page sweep with real-layout axe (incl. colour contrast)
        crashed = []
        for path in PROTECTED:
            driver.get(WEB + path); settle(1.3)
            body = driver.find_element(By.TAG_NAME, "body").text
            if "Something went wrong" in body or "Unexpected Application Error" in body:
                crashed.append(path)
            axe_report[path] = axe_run(path)
        record("pages: none of the %d protected routes shows the error boundary" % len(PROTECTED), "PASSED" if not crashed else "FAILED", ", ".join(crashed))
        for path, viol in axe_report.items():
            serious = [v for v in viol if v["impact"] in ("serious", "critical")]
            status = "PASSED" if not viol else ("FAILED" if serious else "WARNING")
            record(f"axe (real Firefox, incl. contrast): {path}", status,
                   "; ".join(f"{v['id']}[{v['impact']}] x{v['count']} {v['nodes'][:2]}" for v in viol)[:700])

        def axe_state(label):
            viol = axe_run(label)
            serious = [v for v in viol if v["impact"] in ("serious", "critical")]
            record(f"axe (real Firefox, incl. contrast), populated state: {label}", "PASSED" if not viol else ("FAILED" if serious else "WARNING"),
                   "; ".join(f"{v['id']}[{v['impact']}] x{v['count']} {v['nodes'][:2]}" for v in viol)[:700])

        def goto(path):
            driver.get(WEB + path); settle(1.5)

        # Full-API coverage on the same live servers: every route from /openapi.json, anonymous / forged / admin / ordinary user.
        try:
            sys.path.insert(0, str(Path(__file__).resolve().parent))
            import api_sweep
            req = urllib.request.Request("http://127.0.0.1:8000/api/auth/login", method="POST",
                                         data=("username=%s&password=%s" % (ADMIN_USER, urllib.parse.quote(ADMIN_PW))).encode(),
                                         headers={"Content-Type": "application/x-www-form-urlencoded"})
            token = json.loads(urllib.request.urlopen(req, timeout=20).read())["access_token"]
            api_sweep.run("http://127.0.0.1:8000", token, record)
        except Exception as e:   # noqa: BLE001 - a crashed sweep must be visible, never silently skipped
            record("api-sweep: ran to completion", "FAILED", f"{type(e).__name__}: {str(e)[:300]}")

        def click_name(label, timeout=20):
            el = WebDriverWait(driver, timeout).until(EC.element_to_be_clickable((By.XPATH, f"//button[normalize-space()='{label}' or @aria-label='{label}']")))
            driver.execute_script("arguments[0].scrollIntoView({block:'center'})", el)
            el.click()
            return el

        # ---------- workflow: data analysis
        try:
            goto("/data-analysis")
            csv = work / "sales.csv"
            csv.write_text("region,amount,qty\nnorth,10,1\nsouth,20,2\nnorth,30,3\neast,40,4\nsouth,50,5\n")
            driver.find_element(By.ID, "data-file").send_keys(str(csv))
            click_name("Analyse")
            wait.until(lambda d: "5 rows, 3 columns" in d.find_element(By.TAG_NAME, "body").text)
            body = driver.find_element(By.TAG_NAME, "body").text
            ok = "30" in body and "Explain with AI" in body
            record("workflow: data analysis upload -> computed statistics shown", "PASSED" if ok else "FAILED")
            axe_state("/data-analysis with results")
            if a.ollama_model:
                click_name("Explain results")
                wait.until(lambda d: "ollama" in d.find_element(By.TAG_NAME, "body").text and "local model" in d.find_element(By.TAG_NAME, "body").text, 90)
                record("workflow: AI explanation produced by real Ollama (shape only; model is random-weight)", "PASSED")
                axe_state("/data-analysis with AI explanation")
            else:
                record("workflow: AI explanation via Ollama", "SKIPPED", "no --ollama-model")
        except Exception as e:
            record("workflow: data analysis", "FAILED", repr(e)[:300])

        # ---------- workflow: website builder real Vite build
        try:
            goto("/website-builder")
            wait.until(lambda d: "Vite build ready" in d.find_element(By.TAG_NAME, "body").text or "Vite build unavailable" in d.find_element(By.TAG_NAME, "body").text)
            if "Vite build unavailable" in driver.find_element(By.TAG_NAME, "body").text:
                record("workflow: website builder real Vite build", "SKIPPED", "toolchain not installed")
            else:
                driver.find_element(By.XPATH, "//label[contains(.,'Site title')]/input").send_keys("E2E Bakery")
                driver.find_element(By.XPATH, "//label[contains(.,'Page 1 section 1 heading')]/input").send_keys("Welcome")
                driver.find_element(By.XPATH, "//label[contains(.,'Page 1 section 1 text')]/textarea").send_keys("Fresh bread daily.")
                click_name("Build with Vite + React")
                wait.until(lambda d: "Built and validated" in d.find_element(By.TAG_NAME, "body").text or "Build validation failed" in d.find_element(By.TAG_NAME, "body").text, 90)
                body = driver.find_element(By.TAG_NAME, "body").text
                record("workflow: website builder real Vite build + validation", "PASSED" if "Built and validated" in body and "assets/" in body else "FAILED", body[body.find("Built"):][:120])
                axe_state("/website-builder with build result")
        except Exception as e:
            record("workflow: website builder", "FAILED", repr(e)[:300])

        # ---------- workflow: assistant chat streaming + local read-aloud
        if a.ollama_model:
            try:
                goto("/assistant")
                box = wait.until(EC.presence_of_element_located((By.CSS_SELECTOR, "textarea[aria-label='Message']")))
                box.send_keys("hello from the e2e test")
                click_name("Send message")
                wait.until(lambda d: len(d.find_elements(By.CSS_SELECTOR, "article")) >= 2, 90)
                wait.until(lambda d: d.find_elements(By.XPATH, "//button[@aria-label='Regenerate response']") or "ollama" in d.find_element(By.TAG_NAME, "body").text, 90)
                time.sleep(1)
                body = driver.find_element(By.TAG_NAME, "body").text
                record("workflow: assistant chat streamed from real Ollama through the UI", "PASSED" if "ollama" in body else "FAILED")
                # A real model must put real text on screen (the earlier random-weight run could only prove the plumbing).
                articles = driver.find_elements(By.CSS_SELECTOR, "article")
                reply = (articles[-1].text if articles else "").strip()
                meta["assistant_reply_chars"] = len(reply)
                record("workflow: assistant reply from the model is non-empty text", "PASSED" if len(reply) >= 3 else "FAILED",
                       f"{len(reply)} characters shown (content quality is judged by a human; see WINDOWS_VERIFICATION.md)")
                axe_state("/assistant with a conversation")
                local = driver.find_elements(By.XPATH, "//button[@aria-label='Read response aloud (local voice)']")
                if local:
                    local[-1].click()
                    time.sleep(6)
                    tok = driver.execute_script("return localStorage.getItem('token') || localStorage.getItem('access_token') || ''")
                    record("workflow: local Piper read-aloud button present and clickable", "PASSED", "audio playback itself is not verifiable headless")
                else:
                    record("workflow: local Piper read-aloud button", "SKIPPED", "local TTS not available")
            except Exception as e:
                record("workflow: assistant chat", "FAILED", repr(e)[:300])
        else:
            record("workflow: assistant chat streamed from Ollama", "SKIPPED", "no --ollama-model")

        for path, marker in (("/marketplace", "arketplace"), ("/agent-tools", "gent")):
            try:
                goto(path)
                text = driver.find_element(By.TAG_NAME, "body").text
                record(f"workflow: {path} renders for an admin", "PASSED" if marker in text else "FAILED", text[:80].replace("\n", " "))
            except Exception as e:
                record(f"workflow: {path}", "FAILED", repr(e)[:200])
        # ---------- informational: light theme (not a pass/fail gate; reported so it is not silently unaudited)
        try:
            driver.execute_script("localStorage.setItem('logguardian_theme','light')")
            light_bad = {}
            for path in ["/dashboard", "/upload", "/assistant", "/data-analysis", "/website-builder", "/settings", "/marketplace"]:
                driver.get(WEB + path); settle(1.3)
                v = axe_run(path)
                if v:
                    light_bad[path] = sorted({x["id"] for x in v})
            record("INFO light theme: axe over 7 key pages", "PASSED" if not light_bad else "WARNING",
                   json.dumps(light_bad)[:500] if light_bad else "no violations")
            driver.execute_script("localStorage.setItem('logguardian_theme','dark')")
        except Exception as e:
            record("INFO light theme sweep", "WARNING", repr(e)[:200])
    finally:
        if driver:
            try:
                driver.quit()
            except Exception:
                pass
        cleanup()
        if procs:
            time.sleep(1)
            leaked = [p for p in (8000, 5173) if port_open(p)]
            record("cleanup: backend :8000 and frontend :5173 are released", "PASSED" if not leaked else "FAILED",
                   ("still listening: %s - servers were not stopped" % leaked) if leaked else "")
        import platform as _pf
        try:
            import selenium as _sel
            meta["selenium"] = getattr(_sel, "__version__", "")
        except Exception:
            pass
        meta.update({"os": _pf.platform(), "python": sys.version.split()[0], "node": (shutil.which("node") or ""),
                     "ollama_model": a.ollama_model or "", "generated": time.strftime("%Y-%m-%dT%H:%M:%S%z")})
        Path(a.report).parent.mkdir(parents=True, exist_ok=True)
        Path(a.report).write_text(json.dumps({"meta": meta, "results": results}, indent=1))
    failed = [r for r in results if r["status"] == "FAILED"]
    print(f"\n{len(results)} steps: " + ", ".join(f"{s}={sum(1 for r in results if r['status']==s)}" for s in ("PASSED", "WARNING", "SKIPPED", "FAILED")))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
