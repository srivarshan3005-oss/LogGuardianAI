"""Safe project import, static indexing and Docker-only execution primitives."""
import ast, hashlib, json, os, re, shutil, subprocess, tempfile, time, uuid, zipfile, threading
from pathlib import Path, PurePosixPath
from app.config import settings

MAX_FILES = settings.zip_max_entries
MAX_PROJECT_BYTES = settings.coding_max_project_bytes
SKIP = {".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build"}
LANG = {".py":"Python",".java":"Java",".js":"JavaScript",".jsx":"JavaScript",".ts":"TypeScript",".tsx":"TypeScript",
".c":"C",".h":"C/C++",".cc":"C++",".cpp":"C++",".hpp":"C++",".cs":"C#",".go":"Go",".rs":"Rust",
".php":"PHP",".sql":"SQL",".html":"HTML",".css":"CSS"}
MANIFESTS = {"pyproject.toml":"Python","requirements.txt":"Python","Pipfile":"Python","pom.xml":"Java","build.gradle":"Java","build.gradle.kts":"Java",
"package.json":"JavaScript/TypeScript","Cargo.toml":"Rust","go.mod":"Go","*.csproj":"C#","composer.json":"PHP"}

def _safe_name(name):
    if "\\" in name or "\x00" in name:
        return False
    p=PurePosixPath(name)
    return not p.is_absolute() and not any(x in ("..","") for x in p.parts) and not (p.parts and ":" in p.parts[0])

def extract_zip(data: bytes, dest: Path):
    if len(data) > settings.coding_max_project_bytes: raise ValueError("ZIP exceeds upload size limit")
    dest.mkdir(parents=True, exist_ok=False)
    total=0; count=0
    try:
        with zipfile.ZipFile(__import__("io").BytesIO(data)) as z:
            for info in z.infolist():
                count+=1
                if count>MAX_FILES: raise ValueError("Project exceeds archive entry limit")
                if not _safe_name(info.filename): raise ValueError("Unsafe archive path")
                mode=(info.external_attr >> 16) & 0o170000
                if mode == 0o120000: raise ValueError("Symbolic links are not allowed")
                if info.is_dir(): continue
                total+=info.file_size
                if total>MAX_PROJECT_BYTES: raise ValueError("Project exceeds extraction limits")
                if info.file_size > 20*1024*1024: raise ValueError("Individual file exceeds limit")
                if info.compress_size and info.file_size/info.compress_size > settings.zip_max_ratio: raise ValueError("Suspicious compression ratio")
                target=dest.joinpath(*PurePosixPath(info.filename).parts)
                target.parent.mkdir(parents=True,exist_ok=True)
                # O_EXCL avoids overwriting a duplicate archive entry.
                fd=os.open(target,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
                with os.fdopen(fd,"wb") as out:
                    with z.open(info) as src: shutil.copyfileobj(src,out, length=1024*1024)
    except Exception:
        shutil.rmtree(dest,ignore_errors=True); raise
    # Flatten a single enclosing directory, without altering archive.
    children=list(dest.iterdir())
    if len(children)==1 and children[0].is_dir():
        inner=children[0]
        for child in list(inner.iterdir()): shutil.move(str(child),str(dest/child.name))
        inner.rmdir()
    return index_project(dest)

def index_project(root: Path):
    files=[]; langs={}; manifests=[]; tests=[]; symbols=[]; imports=[]; findings=[]
    for path in sorted(root.rglob("*")):
        if not path.is_file() or any(x in SKIP for x in path.parts): continue
        rel=path.relative_to(root).as_posix()
        if path.is_symlink(): continue
        size=path.stat().st_size
        if size>2*1024*1024: continue
        ext=path.suffix.lower(); lang=LANG.get(ext)
        if lang: langs[lang]=langs.get(lang,0)+1
        if path.name in MANIFESTS or path.name.endswith(".csproj"): manifests.append(rel)
        if re.search(r"(^|/)(test|tests|spec)(/|$)|(^|/)(test_|.*_test\.py$)",rel,re.I): tests.append(rel)
        try: content=path.read_text("utf-8")
        except (UnicodeDecodeError,OSError): content=""
        files.append({"path":rel,"size":size,"sha256":hashlib.sha256(path.read_bytes()).hexdigest(),"language":lang})
        if ext==".py" and content:
            try:
                tree=ast.parse(content)
                for node in ast.walk(tree):
                    if isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef)): symbols.append({"path":rel,"name":node.name,"line":node.lineno,"kind":type(node).__name__})
                    elif isinstance(node,(ast.Import,ast.ImportFrom)): imports.append({"path":rel,"line":node.lineno,"module":getattr(node,"module",None) or ",".join(x.name for x in getattr(node,"names",[]))})
            except SyntaxError as e:
                findings.append({"file_path":rel,"line_number":e.lineno,"category":"Syntax","severity":"high","description":"Python syntax error","root_cause":e.msg,"evidence":(content.splitlines()[e.lineno-1] if e.lineno and e.lineno<=len(content.splitlines()) else "")[:500],"suggested_fix":"Correct the syntax at the reported line.","verification_status":"unverified","confirmed":True})
        elif content:
            for line_no,line in enumerate(content.splitlines(),1):
                m=re.match(r"\s*import\s+([\w.$]+)|\s*from\s+([\w.$]+)\s+import",line)
                if m: imports.append({"path":rel,"line":line_no,"module":m.group(1) or m.group(2)})
    ecosystems=sorted(set(MANIFESTS.get(Path(x).name) or ("C#" if x.endswith(".csproj") else "") for x in manifests)-{""})
    framework_patterns={
        "FastAPI":("fastapi",), "Django":("django",), "Flask":("flask",),
        "React":('"react"',"react-dom"), "Next.js":("next",), "Express":("express",),
        "Vue":('"vue"',), "Angular":("@angular/",), "Vite":('"vite"',),
        "Spring Boot":("spring-boot",), "JUnit":("junit",),
        "Gin":('"github.com/gin-gonic/gin"',), "Laravel":('"laravel/framework"',),
        "Symfony":('"symfony/"',), "Actix Web":("actix-web",), "Axum":("axum",),
    }
    manifest_text="\n".join((root/m).read_text("utf-8",errors="ignore").lower() for m in manifests if (root/m).is_file())
    frameworks=sorted(name for name,needles in framework_patterns.items() if any(n.lower() in manifest_text for n in needles))
    checks=[]
    if "Python" in ecosystems or any(f["language"]=="Python" for f in files): checks += [{"id":"python.pytest","ecosystem":"python","label":"pytest"},{"id":"python.compile","ecosystem":"python","label":"Python compile check"}]
    if "JavaScript/TypeScript" in ecosystems: checks += [{"id":"node.npm_test","ecosystem":"node","label":"npm test"},{"id":"node.npm_build","ecosystem":"node","label":"npm build"}]
    if any(Path(x).name=="pom.xml" for x in manifests): checks += [{"id":"java.maven_test","ecosystem":"java","label":"Maven tests"}]
    if any(Path(x).name in ("build.gradle","build.gradle.kts") for x in manifests): checks += [{"id":"java.gradle_test","ecosystem":"java","label":"Gradle tests"}]
    return {"files":files,"file_count":len(files),"languages":langs,"frameworks":frameworks,"manifests":manifests,"ecosystems":ecosystems,"tests":tests,"symbols":symbols[:10000],"imports":imports[:20000],"findings":findings,"checks":checks}

COMMANDS={
 "python.pytest":("python:3.12-slim",["python","-m","pytest","-q"]),
 "python.compile":("python:3.12-slim",["python","-m","compileall","-q","."]),
 "node.npm_test":("node:22-bookworm-slim",["npm","test","--","--run"]),
 "node.npm_build":("node:22-bookworm-slim",["npm","run","build"]),
 "java.maven_test":("maven:3.9-eclipse-temurin-21",["mvn","-B","test"]),
 "java.gradle_test":("gradle:8.10-jdk21",["gradle","test","--no-daemon"]),
}
def run_docker(workspace: Path, command_id: str, timeout=None):
    if command_id not in COMMANDS: raise ValueError("Command is not allowlisted")
    image,cmd=COMMANDS[command_id]
    timeout = timeout or settings.coding_execution_timeout_seconds
    if shutil.which("docker") is None: return {"status":"NOT AVAILABLE","diagnostic":"Docker CLI is not installed; project execution is refused. Install Docker Desktop/Engine and verify `docker info`. No host fallback is permitted."}
    try: subprocess.run(["docker","info"],capture_output=True,text=True,timeout=8,check=True)
    except Exception as e: return {"status":"NOT AVAILABLE","diagnostic":f"Docker daemon unavailable ({type(e).__name__}); project execution is refused. Start Docker and verify `docker info`."}
    started=time.monotonic()
    with tempfile.TemporaryDirectory(prefix="lg-m4-") as td:
        copy=Path(td)/"workspace"
        sandbox_ignored=shutil.ignore_patterns(*SKIP,".env",".env.*","*.pem","*.key","*.p12","*.pfx",
                                               "id_rsa","id_ed25519","credentials.json","secrets.*","*.tfstate")
        shutil.copytree(workspace,copy,symlinks=False,ignore=sandbox_ignored)
        # Permissions are relaxed only on the disposable bind-mounted copy.
        os.chmod(td,0o755); os.chmod(copy,0o777)
        for item in copy.rglob("*"):
            if item.is_dir(): os.chmod(item,0o777)
            elif item.is_file(): os.chmod(item,0o666)
        name="lg-m4-"+uuid.uuid4().hex[:16]
        argv=["docker","run","--name",name,"--network=none","--read-only","--cap-drop=ALL","--security-opt=no-new-privileges",
              "--pids-limit=128","--memory=768m","--cpus=1.0","--storage-opt","size=512m",
              "--tmpfs","/tmp:rw,noexec,nosuid,size=64m","--user","65534:65534",
              "--mount",f"type=bind,src={copy},dst=/workspace,rw","--workdir","/workspace",
              "--env","HOME=/tmp","--env","CI=true","--entrypoint","",image,*cmd]
        captured={"stdout":bytearray(),"stderr":bytearray(),"truncated":False}
        def drain(stream,key):
            while True:
                chunk=stream.read(8192)
                if not chunk: break
                remaining=20000-len(captured[key])
                if remaining>0: captured[key].extend(chunk[:remaining])
                if len(chunk)>remaining: captured["truncated"]=True
        proc=None
        try:
            proc=subprocess.Popen(argv,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
            readers=[threading.Thread(target=drain,args=(proc.stdout,"stdout"),daemon=True),
                     threading.Thread(target=drain,args=(proc.stderr,"stderr"),daemon=True)]
            for thread in readers: thread.start()
            try: code=proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                # Killing the named container terminates its complete container
                # process namespace, including descendants, if the daemon is alive.
                subprocess.run(["docker","kill",name],capture_output=True,timeout=8)
                proc.kill(); proc.wait(timeout=5)
                for thread in readers: thread.join(timeout=3)
                return {"status":"timeout","exit_code":None,"stdout":captured["stdout"].decode("utf-8","replace"),
                        "stderr":"Execution timed out; container kill was requested.","output_truncated":captured["truncated"],
                        "duration_ms":int((time.monotonic()-started)*1000)}
            for thread in readers: thread.join(timeout=5)
            return {"status":"completed" if code==0 else "failed","exit_code":code,
                    "stdout":captured["stdout"].decode("utf-8","replace"),"stderr":captured["stderr"].decode("utf-8","replace"),
                    "output_truncated":captured["truncated"],"duration_ms":int((time.monotonic()-started)*1000),
                    "sandbox_config":{"network":"none","read_only_root":True,"non_root":"65534:65534","memory":"768m",
                                      "cpus":1.0,"pids":128,"storage_limit":"512m","capabilities":"dropped"}}
        finally:
            if proc is not None and proc.poll() is None:
                proc.kill()
            subprocess.run(["docker","rm","-f",name],capture_output=True,timeout=8)
