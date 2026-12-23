"""Inspect a portable release, or start its local server from the bundled launcher."""
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import time
from urllib.request import ProxyHandler, build_opener
import webbrowser


APP_REQUIRED = (
    "启动临场.cmd", "环境自检.cmd", "manifest.json", "app/backend/app/main.py",
    "app/backend/alembic.ini", "app/backend/pyproject.toml",
    "app/frontend/dist/index.html", "app/scripts/doctor_portable.py",
)
DEPS = "fastapi uvicorn sqlalchemy alembic pydantic_settings multipart numpy onnxruntime"
HTTP = build_opener(ProxyHandler({}))


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def excluded(name):
    name = name.lower()
    return (name in {".env", ".git", ".venv", "__pycache__", ".pytest_cache", "node_modules",
                     ".ssh", "credentials", "credentials.json", "direct_url.json", "pyvenv.cfg"}
            or name.startswith((".env.", "__editable__", "id_rsa", "id_ed25519"))
            or name.endswith((".pyc", ".pyo", ".pem", ".key", ".pfx", ".ppk", ".log",
                              ".sqlite", ".sqlite3", ".sqlite3-wal", ".sqlite3-shm", ".db", ".part")))


def is_link(path):
    return path.is_symlink() or getattr(path, "is_junction", lambda: False)()


def inspect_bundle(root, app_only=False, pristine=False):
    problems = []
    manifest = {}
    required = APP_REQUIRED + (("升级说明.txt",) if app_only else (
        "使用说明.txt", "runtime/python/python.exe", "runtime/ffmpeg/ffmpeg.exe", "runtime/ffmpeg/ffprobe.exe"))
    for relative in required:
        if not (root / relative).is_file():
            problems.append(f"缺少关键文件：{relative}")
    for folder in ("app/backend/alembic/versions", *(() if app_only else ("data",))):
        if not (root / folder).is_dir():
            problems.append(f"缺少目录：{folder}")
    if pristine:
        for folder in ("data", "runtime"):
            if app_only and (root / folder).exists():
                problems.append(f"增量包不应包含 {folder}/")
        if not app_only and (root / "data").is_dir() and {p.name for p in (root / "data").iterdir()} != {".gitkeep"}:
            problems.append("待分发包 data/ 必须只有 .gitkeep")
    for current, dirs, files in os.walk(root):
        base = Path(current)
        if base == root and "data" in dirs:
            dirs.remove("data")  # User data is expected after the first launch.
            if is_link(root / "data"):
                problems.append("data/ 不可指向符号链接")
        for name in dirs + files:
            path = base / name
            if excluded(name) or is_link(path) or name.lower().endswith(".pth"):
                problems.append(f"存在隐私或开发残留：{path.relative_to(root)}")
    try:
        manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
        if (not isinstance(manifest, dict) or not isinstance(manifest["models"], list)
                or manifest["package_type"] not in ("full", "app-only")
                or not all(key in manifest for key in ("version", "built_at", "python_version", "ffmpeg"))):
            raise ValueError("字段无效")
        if pristine and (manifest["package_type"] == "app-only") != app_only:
            raise ValueError("包类型不匹配")
        model_dir = root / "app/models"
        weights = {path.name for path in model_dir.glob("*.onnx")}
        expected = {}
        for item in manifest["models"]:
            name, digest = item["name"], item["sha256"]
            if name not in weights or name in expected:
                raise ValueError(f"模型条目重复或文件缺失：{name}")
            expected[name] = digest
        if weights != expected.keys():
            problems.append("实际 ONNX 模型与 manifest.json 不一致")
        for name, digest in expected.items():
            weight = model_dir / name
            if sha256(weight) != digest:
                problems.append(f"模型 SHA-256 不匹配：{name}")
            sidecar = weight.with_suffix(".meta.json")
            if sidecar.is_file():
                meta = json.loads(sidecar.read_text(encoding="utf-8"))
                if meta.get("sha256") != digest:
                    problems.append(f"模型元数据 SHA-256 不匹配：{sidecar.name}")
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        problems.append(f"manifest.json 或模型元数据无效：{exc}")
    return problems, manifest


def bundle_env(root, data):
    env = {key: value for key, value in os.environ.items()
           if key.upper() not in {"PYTHONPATH", "PYTHONHOME", "DB_PATH", "DATA_DIR", "FILES_DIR", "VLM_API_KEY",
                                  "REVIEW_PORT", "UVICORN_PORT", "SERVER_PORT", "REFEREE_MODELS_DIR",
                                  "__PYVENV_LAUNCHER__", "VIRTUAL_ENV"}}
    env.update(DATA_DIR=str(data), FILES_DIR=str(data / "files"), DB_PATH=str(data / "app.sqlite3"),
               REFEREE_MODELS_DIR=str(root / "app/models"), PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1",
               PATH=str(root / "runtime/ffmpeg") + os.pathsep + os.environ.get("PATH", ""))
    return env


def python_command(root):
    return [str(root / "runtime/python/python.exe"), "-I", "-B", "-X", "utf8"]


def run_checked(args, env, cwd):
    result = subprocess.run(args, env=env, cwd=cwd, capture_output=True, encoding="utf-8",
                            errors="replace", timeout=35, check=False)
    if result.returncode:
        raise RuntimeError((result.stderr or result.stdout).strip() or f"退出码 {result.returncode}")
    return result.stdout.strip()


def health(port):
    with HTTP.open(f"http://127.0.0.1:{port}/api/health", timeout=1) as response:
        payload = json.load(response)
        return response.status == 200 and payload.get("status") == "ok" and payload.get("db_ready") is True


def smoke_test(root):
    with TemporaryDirectory(prefix="临场 自检 ") as directory:
        data = Path(directory)
        stop = data / ".stop"
        log = data / "smoke.log"
        with log.open("w+b") as stream:
            process = subprocess.Popen(
                [*python_command(root), str(root / "app/scripts/doctor_portable.py"),
                 "--bundle-root", str(root), "--serve-smoke", str(data)],
                cwd=root / "app/backend", env=bundle_env(root, data), stdout=stream, stderr=stream,
            )
            try:
                for _ in range(160):
                    if process.poll() is not None:
                        raise RuntimeError("服务提前退出")
                    try:
                        port = json.loads((data / ".server.json").read_text(encoding="utf-8"))["port"]
                        if health(port):
                            break
                    except (OSError, ValueError, KeyError):
                        pass
                    time.sleep(0.25)
                else:
                    raise RuntimeError("等待 /api/health 超时")
                for path in ("/", "/api/detectors"):
                    with HTTP.open(f"http://127.0.0.1:{port}{path}", timeout=5) as response:
                        if response.status != 200:
                            raise RuntimeError(f"{path} HTTP {response.status}")
                stop.touch()
                if process.wait(timeout=12) != 0:
                    raise RuntimeError("服务未正常退出")
            except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
                stream.seek(0)
                raise RuntimeError(f"{exc}\n{stream.read().decode('utf-8', errors='replace')[-3000:]}") from exc
            finally:
                if process.poll() is None:
                    stop.touch()
                    try:
                        process.wait(timeout=8)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()
    return {"/api/health": 200, "/": 200, "/api/detectors": 200}


def diagnose(root, smoke):
    problems, _ = inspect_bundle(root)
    result = {"ok": False, "errors": problems, "python": None, "ffmpeg": {}, "smoke": None}
    if problems:
        return result
    env = bundle_env(root, root / "data")
    cwd = root / "app/backend"
    try:
        with TemporaryDirectory(dir=root / "data", prefix=".doctor-"):
            pass
    except OSError as exc:
        problems.append(f"data/ 不可写：{exc}")
    try:
        code = "import " + DEPS.replace(" ", ", ") + "; import platform; print(platform.python_version())"
        result["python"] = run_checked([*python_command(root), "-c", code], env, cwd)
        if tuple(map(int, result["python"].split(".")[:2])) < (3, 11):
            raise RuntimeError("Python 需 3.11 或更新版本")
    except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as exc:
        problems.append(f"便携 Python 或核心依赖自检失败：{exc}")
    for name in ("ffmpeg", "ffprobe"):
        try:
            result["ffmpeg"][name] = run_checked(
                [str(root / f"runtime/ffmpeg/{name}.exe"), "-version"], env, cwd).splitlines()[0]
        except (OSError, RuntimeError, IndexError, subprocess.TimeoutExpired) as exc:
            problems.append(f"{name} 自检失败：{exc}")
    if smoke and not problems:
        try:
            result["smoke"] = smoke_test(root)
        except (OSError, RuntimeError) as exc:
            problems.append(f"uvicorn 活体自检失败：{exc}")
    result["ok"] = not problems
    return result


@contextmanager
def listener(ports):
    with socket.socket() as sock:
        for port in ports:
            try:
                sock.bind(("127.0.0.1", port))
                sock.listen()
                break
            except OSError:
                continue
        else:
            raise RuntimeError("找不到可用的本机端口")
        yield sock


def serve(root, data, smoke=False):
    import uvicorn

    env = bundle_env(root, data)
    for key in list(os.environ):
        if key not in env:
            del os.environ[key]
    os.environ.update(env)
    os.chdir(root / "app/backend")
    with listener([0] if smoke else range(8000, 65536)) as sock:
        port = sock.getsockname()[1]
        os.environ["REVIEW_PORT"] = str(port)
        server = uvicorn.Server(uvicorn.Config("app.main:app", host="127.0.0.1", port=port, access_log=False))
        done = threading.Event()

        def watch():
            while not done.wait(0.25):
                if smoke:
                    if (data / ".stop").exists():
                        server.should_exit = True
                        return
                else:
                    try:
                        if server.started and health(port):
                            webbrowser.open(f"http://127.0.0.1:{port}/")
                            return
                    except (OSError, ValueError):
                        pass

        print(f"临场服务地址 http://127.0.0.1:{port}/，按 Ctrl+C 停止。", flush=True)
        watcher = threading.Thread(target=watch, daemon=True)
        watcher.start()
        try:
            # The FastAPI lifespan owns app.db.instance_lock for this data directory.
            server.run(sockets=[sock])
            return 0 if server.started else 1
        finally:
            done.set()
            watcher.join(timeout=2)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle-root", type=Path, required=True)
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--launch", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--serve-smoke", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    root = args.bundle_root.resolve()
    if args.serve_smoke:
        return serve(root, args.serve_smoke, smoke=True)
    result = diagnose(root, args.smoke)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    elif result["ok"]:
        print(f"环境自检通过。Python {result['python']}")
        for version in result["ffmpeg"].values():
            print(version)
        if result["smoke"]:
            print("活体自检通过：/api/health、/、/api/detectors 均返回 200，服务已关闭。")
    else:
        for problem in result["errors"]:
            print(f"自检失败：{problem}")
    if result["ok"] and args.launch:
        return serve(root, root / "data")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
