"""Project installer and optional Haina setup. Run with python -I -B -S."""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import stat
import sys
import tempfile

NAME = "shopping-research-cn"
DEST = Path(".agents/skills") / NAME
PREF = Path("." + NAME) / "mode.local.json"
FILES = ["SKILL.md", "agents/openai.yaml", "scripts/jd.cua.js", "scripts/requirements.txt"]
FILES += [f"references/{s}.md" for s in
          "batch category-metrics comparison-schema decision interview live review haina setup".split()]
FILES += [f"scripts/{s}.py" for s in
          "audit batch decision focus history live sources haina initialize".split()]
MCP = """[mcp_servers.haina]
url = "https://gw-openapi.zhidemai.com/ai-mcp/streamable/mcp"
env_http_headers = { "x-api-key" = "HAINA_API_KEY" }
required = false
enabled_tools = ["product_search_pro", "discount_search", "product_basic_search", "product_sku_search", "product_parameter_search", "product_comment_search"]
"""


class Stop(Exception):
    pass


def checked(root, relative):
    path = root
    for part in Path(relative).parts:
        path = path / part
        try:
            info = path.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 1024:
            raise Stop("unsafe_path")
        if not (stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode)):
            raise Stop("unsafe_type")
    return path


def install(root):
    source = Path(__file__).absolute().parents[1]
    dest = checked(root, DEST)
    if source not in (root / NAME, dest):
        raise Stop("open_project_root")
    if source != dest:
        checked(root, NAME)
    payload = {}
    for rel in FILES:
        f = checked(source, rel)
        if not f.is_file() or not f.stat().st_size:
            raise Stop("missing_file " + rel)
        payload[rel] = f.read_bytes()
    status = "present"
    if not dest.exists():
        dest.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=dest.parent) as temp:
            stage = Path(temp) / NAME
            for rel, data in payload.items():
                file = stage / rel
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_bytes(data)
            if dest.exists():
                raise Stop("target_changed")
            stage.rename(dest)
        status = "installed"
    changed = []
    for rel, data in payload.items():
        f = checked(dest, rel)
        if not f.is_file() or f.read_bytes() != data:
            changed.append(rel)
    if changed:
        raise Stop("different_files " + ", ".join(changed))
    return status


def preference(root, choice=None):
    path = checked(root, PREF)
    previous = None
    if path.exists():
        doc = json.loads(path.read_text(encoding="utf8"))
        if doc not in ({"mode": "basic"}, {"mode": "api"}):
            raise Stop("preference_conflict")
        previous = doc["mode"]
    if choice and choice != previous:
        ignore = checked(root, PREF.parent / ".gitignore")
        ignore.parent.mkdir(exist_ok=True)
        rules = "/.gitignore\n/mode.local.json\n"
        if not ignore.exists():
            with ignore.open("x", encoding="utf8") as f:
                f.write(rules)
        elif ignore.read_text(encoding="utf8") != rules:
            raise Stop("local_ignore_conflict")
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            new = Path(tmp) / PREF.name
            new.write_text(json.dumps({"mode": choice}) + "\n", encoding="utf8")
            new.replace(path)
        return choice
    return previous


def mcp_config(root, create):
    path = checked(root, ".codex/config.toml")
    if not path.exists():
        if not create:
            return "absent"
        path.parent.mkdir(exist_ok=True)
        with path.open("x", encoding="utf8") as f:
            f.write(MCP)
        return "created_unverified"
    raw = path.read_text(encoding="utf-8-sig")
    if raw.strip() == MCP.strip():
        return "present_unverified"
    if sys.version_info >= (3, 11):
        import tomllib
        servers = tomllib.loads(raw).get("mcp_servers", {})
        if isinstance(servers, dict) and servers.get("haina") == tomllib.loads(MCP)["mcp_servers"]["haina"]:
            return "present_unverified"
    return "review_existing"


def probe(root):
    script = checked(root, DEST / "scripts/haina.py")
    spec = importlib.util.spec_from_file_location("shopping_haina", script)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    result = mod.run([{"tool": "search", "query": "高速吹风机"}], online=True, limit=1)
    item = result["results"][0]
    return dict(state=item["state"], calls=result["calls"], count=len(item.get("rows", [])))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["install", "status", "basic", "api", "mcp", "probe"])
    parser.add_argument("--free-confirmed", action="store_true")
    args = parser.parse_args()
    root = Path.cwd()
    if sys.version_info < (3, 10):
        raise Stop("python_310_required")
    if args.action == "install":
        status = install(root)
    else:
        if not checked(root, DEST / "SKILL.md").is_file():
            raise Stop("install_first")
        if Path(__file__).absolute().parents[1] != root / DEST:
            raise Stop("run_installed_script")
        status = install(root)
    choice = args.action if args.action in ("basic", "api") else None
    mode = preference(root, choice)
    out = dict(skill=status, files=len(FILES), mode=mode or "ask",
               key_present=bool(os.environ.get("HAINA_API_KEY", "").strip()))
    if args.action in ("probe", "mcp") and mode != "api":
        raise Stop("api_opt_in_required")
    if args.action == "probe":
        if not args.free_confirmed:
            raise Stop("free_confirmation_required")
        out["api"] = probe(root)
    if args.action == "mcp" and not out["key_present"]:
        raise Stop("key_required")
    try:
        out["mcp"] = mcp_config(root, args.action == "mcp")
    except (Stop, OSError, ValueError):
        out["mcp"] = "review_existing"
    out["next"] = ("ask_api" if not mode else "ask_product" if mode == "basic"
                   else "guide_key" if not out["key_present"] else "check_quota_or_skip")
    if args.action == "probe" and out["api"]["calls"]:
        out["next"] = "ask_product"
    print(json.dumps(out))


if __name__ == "__main__":
    try:
        main()
    except Stop as exc:
        print(json.dumps({"stopped": str(exc)}))
        sys.exit(2)
    except (OSError, ValueError, ImportError, RuntimeError):
        print(json.dumps({"stopped": "check_local_files_or_connection"}))
        sys.exit(2)
