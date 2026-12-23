"""Build a Windows portable directory or an app-only update from this checkout."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import sysconfig
from tempfile import TemporaryDirectory
import tomllib
from zipfile import ZIP_DEFLATED, ZipFile

if __package__:
    from .doctor_portable import excluded, inspect_bundle, is_link, python_command, sha256
else:
    from doctor_portable import excluded, inspect_bundle, is_link, python_command, sha256


PROJECT_ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = r"""@echo off
setlocal DisableDelayedExpansion
chcp 65001 >nul
set "PATH=%~dp0runtime\ffmpeg;%PATH%"
set "DATA_DIR=%~dp0data"
set "FILES_DIR=%~dp0data\files"
set "DB_PATH=%~dp0data\app.sqlite3"
rem app.db.instance_lock is held by the server for its entire lifespan.
"%~dp0runtime\python\python.exe" -I -B -X utf8 "%~dp0app\scripts\doctor_portable.py" --bundle-root "%~dp0." --launch
if not errorlevel 1 exit /b 0
echo 临场启动失败。请运行环境自检并查看 "%~dp0data\logs\app.log"。
pause
exit /b 1
"""
DOCTOR = r"""@echo off
setlocal DisableDelayedExpansion
chcp 65001 >nul
"%~dp0runtime\python\python.exe" -I -B -X utf8 "%~dp0app\scripts\doctor_portable.py" --bundle-root "%~dp0." --smoke
set "RESULT=%ERRORLEVEL%"
pause
exit /b %RESULT%
"""
README = """临场 · 裁判复盘工作台
解压完整目录，双击「启动临场.cmd」。自检通过后，浏览器将自动打开。
关闭服务请在启动窗口按 Ctrl+C，等待退出。
比赛资料、数据库、导出文件和日志位于 data/。备份时先关闭服务，再复制整个 data/。
升级前备份 data/，再按「升级说明.txt」替换 app/。同目录保留 runtime/ 和 data/。
启动失败请运行「环境自检.cmd」，并查看 data/logs/app.log。
端口会自动切换。若 Windows 阻止执行，先核对发行来源与 ZIP 摘要。
"""
UPGRADE = """关闭临场服务并备份现有 data/。
将现有 app/ 改名为 app-backup/，再把本包 app/、manifest.json 与两个 .cmd 复制到便携包根目录。
保留原 runtime/、data/ 和使用说明.txt。双击「环境自检.cmd」检查运行时兼容性，再启动。
新版本可能升级数据库。回退时同时恢复旧 app/、manifest.json 和升级前的 data/ 备份。
如果自检提示运行时缺少依赖，请使用新版完整包，并在关闭服务后迁入备份的 data/。
"""


def tree_files(source):
    if not source.is_dir():
        raise ValueError(f"缺少目录：{source}")
    if is_link(source):
        raise ValueError(f"来源目录不可为符号链接：{source}")
    for parent, dirs, files in os.walk(source):
        base = Path(parent)
        dirs[:] = sorted(name for name in dirs if not excluded(name) and not is_link(base / name))
        for name in sorted(files):
            path = base / name
            if not excluded(name) and not is_link(path) and not name.lower().endswith(".pth"):
                yield path


def app_files(project, include_models):
    files = {}
    for relative in ("backend/app", "backend/alembic", "frontend/dist"):
        for path in tree_files(project / relative):
            if relative == "frontend/dist" or path.suffix == ".py":
                files[Path("app") / path.relative_to(project)] = path
    for relative in ("backend/alembic.ini", "backend/pyproject.toml", "scripts/doctor_portable.py"):
        files[Path("app") / relative] = project / relative
    if include_models:
        for model in sorted((project / "models").glob("*.onnx")):
            for path in (model, model.with_suffix(".meta.json")):
                if path.is_file():
                    files[Path("app/models") / path.name] = path
    return files


def python_files(runtime):
    packages = Path(sysconfig.get_path("purelib"))
    version = ".".join(map(str, sys.version_info[:3]))
    if runtime:
        executable = runtime / "python.exe"
        if (runtime / "Scripts/python.exe").is_file():
            executable = runtime / "Scripts/python.exe"
        if not executable.is_file():
            raise ValueError(f"找不到 python.exe：{runtime}")
        code = ("import json, struct, sys, sysconfig; print(json.dumps([sys.base_prefix, "
                "sysconfig.get_path('purelib'), list(sys.version_info[:3]), struct.calcsize('P')]))")
        probe = subprocess.run([str(executable), "-I", "-B", "-c", code], capture_output=True,
                               text=True, encoding="utf-8", env={**os.environ, "PYTHONUTF8": "1"},
                               check=True, timeout=20)
        base, candidate, info, pointer_size = json.loads(probe.stdout)
        # Embeddable Python may report the system installation as its prefix.
        base = runtime if executable.parent == runtime else Path(base)
        candidate = Path(candidate)
        if candidate.is_dir() and candidate.is_relative_to(runtime):
            packages = candidate
        elif (runtime / "Lib/site-packages").is_dir():
            packages = runtime / "Lib/site-packages"
        else:
            import struct
            if tuple(info[:2]) != sys.version_info[:2] or pointer_size != struct.calcsize("P"):
                raise ValueError("指定运行时缺少自身依赖，且与构建解释器的 Python ABI 不一致")
        version = ".".join(map(str, info))
    else:
        base = Path(sys.base_prefix)
    if tuple(map(int, version.split(".")[:2])) < (3, 11):
        raise ValueError("便携 Python 必须为 3.11 或更新版本")
    files = {Path("python.exe"): base / "python.exe"}
    for pattern in ("*.dll", "*.pyd", "python*.zip", "LICENSE*"):
        files.update({Path(path.name): path for path in base.glob(pattern) if path.is_file()})
    if not any(path.suffix == ".zip" for path in files) and not (base / "Lib/encodings").is_dir():
        raise ValueError(f"便携 Python 缺少标准库：{base}")
    for folder in ("Lib", "DLLs", "tcl"):
        if (base / folder).is_dir():
            for path in tree_files(base / folder):
                relative = path.relative_to(base)
                if "site-packages" not in relative.parts and "ensurepip" not in relative.parts:
                    files[relative] = path
    for path in tree_files(packages):
        relative = path.relative_to(packages)
        if not relative.parts[0].startswith("referee_review_v2"):
            files[Path("Lib/site-packages") / relative] = path

    # Native wheels can depend on the VC++ C++ runtime beyond Python's own DLLs.
    system = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"
    for name in ("msvcp140.dll", "msvcp140_1.dll", "msvcp140_2.dll", "msvcp140_atomic_wait.dll",
                 "msvcp140_codecvt_ids.dll", "concrt140.dll"):
        if (system / name).is_file():
            files.setdefault(Path(name), system / name)
    archive = sorted(str(path) for path in files if path.suffix == ".zip" and path.parent == Path("."))
    pth = f"python{''.join(version.split('.')[:2])}._pth"
    paths = [".", *archive, "DLLs", "Lib", "Lib/site-packages", "../../app/backend", "import site"]
    return {Path("runtime/python") / path: source for path, source in files.items()}, pth, "\n".join(paths) + "\n", version


def ffmpeg_files(directory):
    result = {}
    for name in ("ffmpeg", "ffprobe"):
        source = directory / f"{name}.exe" if directory else shutil.which(name)
        if not source or not Path(source).is_file():
            raise ValueError(f"缺少 {name}.exe，请准备 Windows FFmpeg 完整构建并指定 --ffmpeg-dir")
        result[Path(f"runtime/ffmpeg/{name}.exe")] = Path(source)
    # Also support shared builds distributed with their adjacent DLLs.
    for base in {path.parent for path in result.values()}:
        for path in sorted(base.glob("*.dll")):
            result.setdefault(Path("runtime/ffmpeg") / path.name, path)
    return result


def archive_bundle(source, target):
    with ZipFile(target, "x", compression=ZIP_DEFLATED) as archive:
        for path in sorted(source.rglob("*")):
            if path.is_file():
                archive.write(path, path.relative_to(source).as_posix())


def build(args, project):
    output = args.output_dir.resolve()
    zipper = output.with_name(output.name + ("-app-update.zip" if args.app_only else ".zip"))
    protected = [project / part for part in ("data", "比赛数据", "backend", "frontend", "models", "scripts", "tests", "docs")]
    protected += [project.parent / part for part in ("比赛资料库", "哨声检测")]
    if any(output.is_relative_to(path.resolve()) for path in protected):
        raise ValueError("输出位置不得在源码、数据或历史目录内")
    missing = []
    if not (project / "frontend/dist/index.html").is_file():
        missing.append("缺少 frontend/dist/index.html，请先在 frontend/ 执行 npm run build")
    files = app_files(project, args.include_models) if not missing else {}
    pth = paths = version = None
    if not args.app_only:
        for kind in ("Python", "FFmpeg"):
            try:
                if kind == "Python":
                    runtime, pth, paths, version = python_files(args.python_runtime)
                    files.update(runtime)
                else:
                    files.update(ffmpeg_files(args.ffmpeg_dir))
            except (ValueError, OSError, subprocess.SubprocessError) as exc:
                missing.append(f"{kind}：{exc}")
    for path in files.values():
        if not path.is_file() or is_link(path):
            missing.append(f"缺少文件或来源为符号链接：{path}")
    if output.exists() or (args.zip and zipper.exists()):
        missing.append("输出目录或 ZIP 已存在，请指定新的输出路径")
    if args.dry_run:
        print(json.dumps({
            "mode": "app-only" if args.app_only else "full", "output_dir": str(output),
            "zip": str(zipper) if args.zip else None, "models_enabled": args.include_models,
            "components": ["app/backend", "app/frontend/dist", "app/scripts", "启动临场.cmd", "环境自检.cmd",
                           "manifest.json", "升级说明.txt" if args.app_only else "使用说明.txt"]
                          + (["app/models"] if args.include_models else [])
                          + ([] if args.app_only else ["runtime/python", "runtime/ffmpeg", "data"]),
            "estimated_bytes": sum(path.stat().st_size for path in files.values() if path.is_file()),
            "missing": missing,
        }, ensure_ascii=False, indent=2))
        return 1 if missing else 0
    if missing:
        raise ValueError("；".join(missing))

    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".portable-", dir=output.parent) as temp:
        staged = Path(temp) / "bundle"
        staged.mkdir()
        for relative, source in files.items():
            target = staged / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
        for name, content in (
            ("启动临场.cmd", LAUNCHER), ("环境自检.cmd", DOCTOR),
            ("升级说明.txt" if args.app_only else "使用说明.txt", UPGRADE if args.app_only else README),
        ):
            (staged / name).write_text(content, encoding="utf-8", newline="\r\n")
        if not args.app_only:
            (staged / "runtime/python" / pth).write_text(paths, encoding="utf-8")
            (staged / "data").mkdir()
            (staged / "data/.gitkeep").touch()
        models = [{"name": model.name, "sha256": sha256(model)}
                  for model in sorted((staged / "app/models").glob("*.onnx"))]
        config = tomllib.loads((staged / "app/backend/pyproject.toml").read_text(encoding="utf-8"))
        manifest = {"version": config["project"]["version"], "built_at": datetime.now(timezone.utc).isoformat(),
                    "package_type": "app-only" if args.app_only else "full", "python_version": version,
                    "ffmpeg": {"included": not args.app_only, "verified": False}, "models": models}
        manifest_path = staged / "manifest.json"
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        problems, _ = inspect_bundle(staged, app_only=args.app_only, pristine=True)
        if problems:
            raise ValueError("；".join(problems))
        if not args.app_only and not args.skip_verify:
            subprocess.run([*python_command(staged), str(staged / "app/scripts/doctor_portable.py"),
                            "--bundle-root", str(staged), "--smoke"], check=True, timeout=180)
            manifest["ffmpeg"]["verified"] = True
            manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        if args.zip:
            temporary_zip = Path(temp) / "release.zip"
            archive_bundle(staged, temporary_zip)
            temporary_zip.rename(zipper)
            print(f"ZIP：{zipper} ({zipper.stat().st_size:,} 字节)\nSHA-256：{sha256(zipper)}")
        staged.rename(output)
    print(f"构建完成：{output}")
    return 0


def main(argv=None, *, project=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--zip", action="store_true")
    parser.add_argument("--app-only", action="store_true")
    models = parser.add_mutually_exclusive_group()
    models.add_argument("--include-models", dest="include_models", action="store_true", default=True)
    models.add_argument("--no-models", dest="include_models", action="store_false")
    parser.add_argument("--python-runtime", type=lambda value: Path(value).resolve())
    parser.add_argument("--ffmpeg-dir", type=lambda value: Path(value).resolve())
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--skip-verify", action="store_true")
    args = parser.parse_args(argv)
    try:
        return build(args, project or PROJECT_ROOT)
    except (ValueError, OSError, subprocess.SubprocessError, KeyError) as exc:
        print(f"构建失败：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
