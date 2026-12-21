"""Verified project install. Run from the target root with python -I -B -S."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
from urllib.request import urlopen
import zipfile

NAME = "shopping-research-cn"
VERSION = "1.1.0"
DIGEST = "9ac9e0d56a6f4bf4567d74f6de863c64ad2c86559e2f848cb140f10241b6cb6c"
URL = f"https://github.com/ye-chiyo/{NAME}/releases/download/v{VERSION}/{NAME}-{VERSION}.zip"
DEST = Path(".agents/skills") / NAME
LIMIT = 2_000_000


class Stop(Exception):
    pass


def inspect_path(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return
    if (stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 1024
            or not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode))):
        raise Stop("unsafe_path")


def safe(root, relative):
    for component in relative.parts:
        root = root / component
        inspect_path(root)
    return root


def files(base):
    result = {}
    for path in base.iterdir():
        inspect_path(path)
        if path.is_dir():
            result.update({path.name + "/" + k: v for k, v in files(path).items()})
        else:
            result[path.name] = path
    return result


def download(archive):
    with (archive.open("rb") if archive else urlopen(URL, timeout=45)) as f:
        raw = f.read(LIMIT + 1)
    if len(raw) > LIMIT or hashlib.sha256(raw).hexdigest() != DIGEST:
        raise Stop("archive_checksum_failed")
    payload = {}
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        for item in z.infolist():
            parts = item.filename.split("/")
            if (len(parts) < 2 or parts[0] != NAME or "\\" in item.filename
                    or ":" in item.filename or set(parts) & {"", ".", ".."}
                    or not stat.S_ISREG(item.external_attr >> 16)):
                raise Stop("unexpected_member")
            payload["/".join(parts[1:])] = z.read(item)
    if len(payload) != len(z.infolist()) or not payload.get("SKILL.md"):
        raise Stop("incomplete_archive")
    return payload


def backup(root, dest):
    directory = safe(root, Path("." + NAME) / "backups")
    directory.mkdir(parents=True, exist_ok=True)
    ignore = safe(directory, Path(".gitignore"))
    if not ignore.exists():
        with ignore.open("x", encoding="ascii") as f:
            f.write("*\n")
    if ignore.read_bytes().strip() != b"*":
        raise Stop("backup_ignore_conflict")
    saved = Path(tempfile.mkdtemp(dir=directory)) / NAME
    dest.rename(saved)
    print(json.dumps({"backup": str(saved.relative_to(root))}), flush=True)
    return saved


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, help="use a local copy of the pinned ZIP")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--replace", action="store_true", help="back up a different installation first")
    action.add_argument("--uninstall", action="store_true", help="move skill to local backup")
    args = parser.parse_args()
    if sys.version_info < (3, 10):
        raise Stop("python_310_required")
    root = Path.cwd()
    dest = safe(root, DEST)
    current = files(dest) if dest.exists() else {}
    if args.uninstall:
        if not dest.exists():
            raise Stop("not_installed")
        backup(root, dest)
        print('{"skill":"uninstalled"}')
        return
    payload = download(args.archive)
    changed = [k for k in sorted(current.keys() | payload.keys())
               if k not in payload or k not in current or current[k].stat().st_size != len(payload[k])
               or current[k].read_bytes() != payload[k]]
    saved = None
    if changed:
        if dest.exists() and not args.replace:
            print(json.dumps({"different_files": changed}))
            raise Stop("confirmation_required")
        dest.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
            stage = Path(tmp) / NAME
            for k, data in payload.items():
                target = stage / k
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
            if dest.exists():
                if not args.replace:
                    raise Stop("target_changed")
                saved = backup(root, dest)
            try:
                stage.rename(dest)
            except OSError:
                if saved and not dest.exists():
                    saved.rename(dest)
                raise
    if {k: v.read_bytes() for k, v in files(dest).items()} != payload:
        raise Stop("post_install_check_failed")
    print(json.dumps({"version": VERSION, "verified": len(payload),
                      "action": "installed" if changed else "present"}), flush=True)
    status = subprocess.run([sys.executable, "-I", "-B", "-S", str(dest / "scripts/initialize.py"), "status"])
    if status.returncode:
        raise Stop("initialization_incomplete")


if __name__ == "__main__":
    try:
        main()
    except Stop as exc:
        print(json.dumps({"stopped": str(exc)}))
        sys.exit(2)
    except (OSError, ValueError, zipfile.BadZipFile):
        print('{"stopped":"check_network_and_project_paths"}')
        sys.exit(2)
