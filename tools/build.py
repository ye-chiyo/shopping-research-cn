"""Build release archives from an explicit list of distributable files."""
import argparse
import hashlib
from pathlib import Path
import subprocess
import sys
import zipfile

NAME = "shopping-research-cn"
VERSION = "1.1.0"
PROJECT = Path(__file__).resolve().parents[1]
PATH = Path(".agents/skills")/NAME
ROOT = next(p for p in (PROJECT,*PROJECT.parents) if (p/PATH/"SKILL.md").is_file())
SKILL = ROOT/PATH
sys.path.insert(0,str(SKILL/"scripts"))
from initialize import FILES
EXTRA = ["README.md","START.md",".gitignore","tests/test_release.py","tools/build.py","tools/install.py"]


def archive(path,members):
    with zipfile.ZipFile(path,"x") as z:
        for key,src in sorted(members.items()):
            info=zipfile.ZipInfo(key)
            info.create_system=3
            info.external_attr=0o100644 << 16
            info.compress_type=zipfile.ZIP_DEFLATED
            z.writestr(info,src.read_bytes().replace(b"\r\n",b"\n"))
    with zipfile.ZipFile(path) as z:
        if z.testzip() or set(z.namelist())!=set(members):
            raise ValueError("incomplete archive")
    return hashlib.sha256(path.read_bytes()).hexdigest()+"  "+path.name


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out",type=Path,default=PROJECT/"dist")
    out=ap.parse_args().out
    out.mkdir(exist_ok=True,parents=True)
    if any(out.iterdir()):
        ap.error("choose an empty output directory")
    source = {(PATH/f).as_posix():SKILL/f for f in FILES}
    source.update({f:PROJECT/f for f in EXTRA})
    for key,path in source.items():
        expected=SKILL if key.startswith(".agents/") else PROJECT
        if not path.is_file() or path.is_symlink() or not path.resolve().is_relative_to(expected):
            raise ValueError("missing or external file: "+key)
        raw=path.read_text(encoding="utf-8")
        if any(phrase in raw for phrase in (str(Path.home())+"/",str(Path.home())+"\\",str(ROOT)+"\\")):
            raise ValueError("local path: "+key)
    subprocess.run([sys.executable,"-B","-S",str(PROJECT/"tests/test_release.py")],check=True)
    prefix=NAME+"-"+VERSION
    standalone={NAME+"/"+f:SKILL/f for f in FILES}
    starter={**standalone, "README.md":PROJECT/"START.md", ".gitignore":PROJECT/".gitignore"}
    hashes=[archive(out/(prefix+".zip"),standalone),
            archive(out/(prefix+"-starter.zip"),starter),
            archive(out/(prefix+"-source.zip"),source)]
    script=(PROJECT/"tools/install.py").read_bytes().replace(b"\r\n",b"\n")
    if hashes[0].split()[0].encode() not in script:
        raise ValueError("refresh pinned skill digest in tools/install.py and installer hash in README.md")
    (out/"install.py").write_bytes(script)
    hashes.append(hashlib.sha256(script).hexdigest()+"  install.py")
    with (out/"SHA256SUMS.txt").open("x",encoding="ascii",newline="\n") as f:
        f.write("\n".join(hashes)+"\n")
    print("\n".join(hashes))
