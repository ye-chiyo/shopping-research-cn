"""Synthetic, offline tests. No browser, real prices, identities or account access."""
import json
import re
import sys
import subprocess
import unittest
from pathlib import Path
from copy import deepcopy
from tempfile import TemporaryDirectory

ROOT = next(p for p in Path(__file__).resolve().parents if (p/'.agents/skills/shopping-research-cn').is_dir())
SKILL=ROOT/'.agents/skills/shopping-research-cn'
S=SKILL/'scripts'
sys.path.insert(0,str(S))
from audit import audit,time_at
from decision import checked
from history import summarize
from live import reconcile,plan
from batch import combine,validated
from sources import imported
from focus import select
import haina
from unittest.mock import patch, Mock
from urllib.error import HTTPError
import os
import shutil
import initialize


class Initialization(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.base = Path(scratch.name)
        self.src = self.base / initialize.NAME
        self.dest = self.base / initialize.DEST
        for rel in initialize.FILES:
            f = self.src / rel
            f.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(SKILL / rel, f)

    def command(self, action, *flags, error=False, fake=False):
        script = (self.src if action == "install" else self.dest) / "scripts/initialize.py"
        env = os.environ.copy()
        env.pop("HAINA_API_KEY", None)
        if fake:
            env["HAINA_API_KEY"] = "synthetic-test-credential"
        p = subprocess.run([sys.executable, "-I", "-B", "-S", str(script), action, *flags],
                           cwd=self.base, env=env, capture_output=True, text=True)
        self.assertEqual(p.returncode, 2 if error else 0, p.stderr)
        self.assertNotIn("synthetic-test-credential",p.stdout+p.stderr)
        return json.loads(p.stdout)

    def test_install_and_skip(self):
        self.assertEqual(self.command("install",fake=True)["next"], "ask_api")
        self.assertEqual(self.command("basic",fake=True)["next"],"ask_product")
        self.assertEqual(self.command("install")["mode"],"basic")
        self.assertFalse((self.base/".codex").exists())
        self.assertEqual(self.command("probe","--free-confirmed",error=True)["stopped"],"api_opt_in_required")

    def test_recover_and_probe(self):
        self.command("install")
        self.assertEqual(self.command("api")["next"],"guide_key")
        self.assertEqual(self.command("status",fake=True)["next"],"check_quota_or_skip")
        self.assertEqual(self.command("probe",error=True)["stopped"],"free_confirmation_required")
        self.assertEqual(self.command("probe","--free-confirmed")["api"]["calls"],0)
        self.assertEqual(self.command("mcp",error=True)["stopped"],"key_required")
        self.assertEqual(self.command("mcp",fake=True)["mcp"],"created_unverified")
        self.assertEqual(self.command("mcp",fake=True)["mcp"],"present_unverified")
        self.assertEqual((self.base/".codex/config.toml").read_text(encoding="utf8"),initialize.MCP)
        self.assertEqual(self.command("basic")["mode"],"basic")

    def test_preserve(self):
        self.command("install")
        self.command("api")
        config = self.base/".codex/config.toml"
        config.parent.mkdir()
        config.write_text("other = true")
        self.assertEqual(self.command("mcp",fake=True)["mcp"],"review_existing")
        self.assertEqual(config.read_text(),"other = true")
        (self.dest/"SKILL.md").write_text("custom")
        self.assertIn("SKILL.md",self.command("install",error=True)["stopped"])
        self.assertEqual((self.dest/"SKILL.md").read_text(),"custom")

    def test_failure_finishes(self):
        self.command("install")
        self.command("api")
        fake = self.dest/"scripts/haina.py"
        for state in ("empty", "http_401", "http_403", "http_429", "http_500", "unverified"):
            fake.write_text("def run(jobs, online, limit):\n"
                            "    assert len(jobs) == limit == 1 and online\n"
                            "    return dict(calls=1, results=[dict(state=%r)])\n" % state)
            result = self.command("probe","--free-confirmed",fake=True)
            self.assertEqual(result["api"]["state"],state)
            self.assertEqual(result["next"],"ask_product")

    @unittest.skipUnless(shutil.which("git"),"git unavailable")
    def test_local_mode(self):
        git_env = {k:v for k,v in os.environ.items() if not k.startswith("GIT_")}
        git_env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        subprocess.run(["git","init","-q"],cwd=self.base,env=git_env,check=True)
        self.command("install")
        self.command("basic")
        self.command("api")
        self.assertFalse((self.base/".gitignore").exists())
        result = subprocess.run(["git","status","--porcelain","--untracked-files=all","--",
                                 str(initialize.PREF.parent)],cwd=self.base,env=git_env,check=True,capture_output=True)
        self.assertEqual(result.stdout,b"")

    def test_incomplete(self):
        (self.src/"references/setup.md").unlink()
        self.assertIn("missing_file",self.command("install",error=True)["stopped"])
        self.assertFalse(self.dest.exists())

    def test_entry(self):
        prompt=lambda p: [line for line in (ROOT/p).read_text(encoding="utf8").splitlines()
                          if line.startswith("> ") and "setup.md" in line]
        self.assertEqual(len(prompt("START.md")),1)
        import hashlib
        readme=(ROOT/"README.md").read_text(encoding="utf8")
        installer=(ROOT/"tools/install.py").read_bytes().replace(b"\r\n",b"\n")
        self.assertIn(hashlib.sha256(installer).hexdigest(), readme)
        self.assertIn("/blob/v1.1.0/README.md", readme)
        self.assertIn(initialize.MCP,(SKILL/"references/haina.md").read_text(encoding="utf8"))


class RemoteInstall(unittest.TestCase):
    def setUp(self):
        import hashlib
        sys.path.insert(0, str(ROOT/"tools"))
        import build
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base=Path(tmp.name)
        self.root=self.base/"test project"
        self.root.mkdir()
        self.dest=self.root/initialize.DEST
        self.zip=self.base/"package.zip"
        build.archive(self.zip,{initialize.NAME+"/"+f:SKILL/f for f in initialize.FILES})
        # Compression may vary between Python builds. Exercise the exact local fixture.
        raw=(ROOT/"tools/install.py").read_text(encoding="utf8")
        digest=hashlib.sha256(self.zip.read_bytes()).hexdigest()
        self.script=self.base/"install.py"
        self.script.write_text(re.sub('DIGEST = "[0-9a-f]{64}"',f'DIGEST = "{digest}"',raw), encoding="utf8")

    def run_cli(self,*args,error=False):
        env=os.environ.copy()
        env.pop("HAINA_API_KEY",None)
        p=subprocess.run([sys.executable,"-I","-B","-S",str(self.script),"--archive",str(self.zip),*args],
                         cwd=self.root,capture_output=True,env=env)
        self.assertEqual(p.returncode,2 if error else 0,p.stdout+p.stderr)
        return [json.loads(l) for l in p.stdout.splitlines()]

    def test_damage(self):
        self.zip.write_bytes(self.zip.read_bytes()+b"changed")
        self.assertEqual(self.run_cli(error=True)[0]["stopped"],"archive_checksum_failed")
        self.assertFalse(self.dest.exists())

    def test_maintenance(self):
        self.assertEqual(self.run_cli()[-1]["next"],"ask_api")
        initialize.preference(self.root,"basic")
        self.assertEqual(self.run_cli()[0]["action"],"present")
        user=self.dest/"SKILL.md"
        user.write_text("edited")
        self.assertEqual(self.run_cli(error=True)[0]["different_files"],["SKILL.md"])
        self.assertEqual(user.read_text(),"edited")
        rows=self.run_cli("--replace")
        self.assertEqual((self.root/rows[0]["backup"]/"SKILL.md").read_text(),"edited")
        self.assertEqual(rows[-1]["mode"],"basic")
        self.assertEqual(user.read_bytes(),(SKILL/"SKILL.md").read_bytes().replace(b"\r\n",b"\n"))
        self.run_cli("--uninstall")
        self.assertFalse(self.dest.exists())
        self.assertEqual(initialize.preference(self.root),"basic")

    def test_link(self):
        outside=self.base/"outside"
        outside.mkdir()
        try:
            (self.root/".agents").symlink_to(outside,target_is_directory=True)
        except OSError:
            if os.name != "nt":
                self.skipTest("symlinks unavailable")
            import _winapi
            _winapi.CreateJunction(str(outside),str(self.root/".agents"))
        self.assertEqual(self.run_cli(error=True)[0]["stopped"],"unsafe_path")
        self.assertFalse((outside/"skills").exists())

NOW=time_at("2025-01-01T10:30:00+08:00")

def fixture():
    spec={"model":"模拟吹风机","version":"标准款"}
    target=dict(id="A",quantity=1,pack_size=1,spec=spec,gates={"风嘴":"pass"},
        evidence={"风嘴":dict(kind="spec",source="手册第3页",finding="含扩散风嘴"),
                  "低噪":dict(kind="test",source="同档横测表1",finding="同距离低3dB")},
        feedback=dict(state="gap",reason="无同版追评"),reason="相同风速更安静",
        tradeoff="机身较长",switch="短途优先折叠款")
    quote=dict(target="A",quantity=1,pack_size=1,spec=deepcopy(spec),region="示例城市",platform="京东",
        seller="模拟店",sku="123456",source="selected",selected=True,url="https://item.jd.com/123456.html",
        observed="2025-01-01T10:00:00+08:00",stock="available",deliverable=True,currency="CNY",
        payable="179",shipping="6",mandatory="0",terms="public",limited=False)
    return dict(targets=[target],quotes=[quote],required=["风嘴"],region="示例城市",max_cny="200",
                ranking=["A"],priorities=["低噪"])

class Offer(unittest.TestCase):
    def setUp(self):
        self.d=fixture()
        self.q=self.d["quotes"][0]
        self.t=self.d["targets"][0]

    def status(self,**kw):
        x = dict(self.d,quotes=[dict(self.q,**kw)])
        return audit(x,NOW)["summary"][0]["status"]

    def test_reject(self):
        for k,v in dict(sku="123457",quantity=2,pack_size=2,shipping=None,mandatory=None,terms="pending",
            selected=False,limited=True,stock="sold_out",payable=195,region="另一城市",deliverable=None,
            url="https://item.jd.com/999999.html",currency="USD",observed="2024-01-01T10:00:00Z",
            source="display",platform="其他",variant_verified=False).items():
            with self.subTest(k=k):
                self.assertEqual(self.status(**{k:v}),"verify_offer")
        for v in (None,0,True,1.0,"1"):
            self.assertEqual(self.status(quantity=v),"verify_offer")
        del self.q["quantity"]
        self.assertEqual(self.status(),"verify_offer")

    def test_accepted_links(self):
        self.assertEqual(self.status(),"compare")
        self.assertEqual(self.status(url="https://item.m.jd.com/product/123456.html"),"compare")
        for name,path in [("淘宝","item.taobao.com/item.htm?id=12"),("天猫","detail.tmall.com/item.htm?id=12"),
                          ("拼多多","mobile.yangkeduo.com/goods.html?goods_id=12")]:
            q=dict(platform=name,url="https://"+path,product_id="12",variant_verified=True)
            self.assertEqual(self.status(**q),"compare")
            self.assertEqual(self.status(**dict(q,product_id="34")),"verify_offer")
            self.assertEqual(self.status(**dict(q,variant_verified=False)),"verify_offer")
            self.assertEqual(self.status(**dict(q,url=q["url"]+"&skuId=34")),"verify_offer")

    def test_consumable(self):
        for x in (self.t,self.q):
            x.update(quantity=2,pack_size=12,unit="瓶",spec=dict(model="模拟水",version="500mL"))
        self.q.update(payable="42",shipping="6")
        self.assertEqual(audit(self.d,NOW)["rows"][0]["per_unit_cny"],"2.0000")
        self.assertEqual(self.status(unit="箱"),"verify_offer")

    def test_ties_and_sold(self):
        self.d["quotes"].append(dict(self.q,payable="139"))
        self.assertEqual(audit(self.d,NOW)["summary"][0]["status"],"verify_offer")
        self.d["quotes"][1].update(platform="JD",selected=False,stock="sold_out",
            observed="2025-01-01T10:01:00+08:00",quantity=None)
        self.d["quotes"].reverse()
        self.assertIn("superseded",audit(self.d,NOW)["rows"][1]["reasons"])

    def test_history(self):
        b=deepcopy(self.d)
        b["quotes"][0].update(payable="139",observed="2025-01-01T10:10:00+08:00")
        x=summarize([self.d,b,b],NOW)
        self.assertEqual(x["groups"][0]["sample_low_cny"],"145.00")
        self.assertEqual(len(x["groups"][0]["samples"]),2)
        b["quotes"][0]["terms"]="eligible"
        self.assertEqual(summarize([b],NOW)["groups"],[])

    def test_history_conflict(self):
        sold=deepcopy(self.d)
        sold['quotes'][0].update(stock="sold_out",payable=None,selected=False)
        out=summarize([self.d,sold],NOW)
        self.assertEqual(out["groups"],[])
        self.assertEqual(out["conflicts"],1)

    def test_not_live(self):
        for extra in (dict(mode="replay"),dict(test=True),dict(simulated=True),dict(replay=True)):
            doc=dict(self.d,**extra)
            self.assertIsNone(checked(doc,NOW)["eligible_first"])
            self.assertFalse(summarize([doc],NOW)["groups"])

    def test_hidden_duplicate(self):
        t=dict(self.t,id="B",spec=dict(model="模拟B",version="标准款"))
        self.d["targets"].append(t)
        self.d["ranking"].append("B")
        q=dict(self.q,target="B",spec=t["spec"])
        self.d["quotes"].extend([q,dict(q,sku="999999",url="https://item.jd.com/999999.html",payable="111")])
        self.assertIsNone(checked(self.d,NOW)["eligible_first"])
        self.d["quotes"].pop(1)
        self.assertEqual(checked(self.d,NOW)["eligible_first"],"A")
        self.d["quotes"][1]["spec"]=t["spec"]=self.t["spec"]
        self.assertIsNone(checked(self.d,NOW)["eligible_first"])

    def test_ranking(self):
        self.assertEqual(checked(self.d,NOW)["eligible_first"],"A")
        self.assertIsNone(checked(self.d,NOW,True)["eligible_first"])
        self.t["needs_reviews"]=True
        self.assertIsNone(checked(self.d,NOW)["eligible_first"])
        self.t["needs_reviews"]=False
        self.t["gates"]["风嘴"]="unknown"
        self.assertIsNone(checked(self.d,NOW)["eligible_first"])
        self.t["gates"]["风嘴"]="fail"
        self.assertIsNone(checked(self.d,NOW)["eligible_first"])
        self.d["weights"]={"低噪":90}
        with self.assertRaises(ValueError):
            checked(self.d,NOW)

    def test_two_products(self):
        t=deepcopy(self.t)
        t.update(id="B",spec=dict(model="模拟B",version="标准款"))
        self.d["targets"].append(t)
        self.assertIsNone(checked(self.d,NOW)["eligible_first"])
        self.d["ranking"].append("B")
        self.d["quotes"].append(dict(self.q,target="B",sku="123457",spec=t["spec"],
                                url="https://item.jd.com/123457.html",payable="129"))
        self.assertEqual(checked(self.d,NOW)["eligible_first"],"A")
        del self.t["evidence"]["低噪"]
        self.assertIsNone(checked(self.d,NOW)["eligible_first"])

class Collection(unittest.TestCase):
    def test_reconcile(self):
        t=dict(sku="123456",version="黑 42",reviews="中评")
        cfg=dict(region="示例城市",targets=[t,t])
        self.assertEqual(len(plan(cfg)),1)
        r=dict(sku=t["sku"],actual=t["sku"],at="2025-01-01T10:01:00+08:00",end="2025-01-01T10:01:10+08:00",
               first=["模拟鞋",["黑","42"],cfg["region"],"1",["¥149"],"¥149",True,False,["包邮"],False],
               counts=[["中评","中评",True,3,2]],reviews=[
               ["黑 42","12-21","京豆子有用","","中评".split()],["黑 42","12-22","穿两周后磨脚","",["中评"]],
               ["白 42","12-22","鞋底开裂","",["中评"]],["黑 42","12-23","少一列",""]])
        def run():
            return reconcile(cfg,[dict(out=[r])],NOW)
        x=run()
        self.assertEqual(x["latest"][0]["state"],"display_only")
        self.assertEqual(x["stats"]["review_groups"],1)
        self.assertIn([t["sku"],"invalid_review",1],x["review_gaps"])
        for p in ["尾款","参考价","政府补贴","2件起","需购2件","已享受：满300减30"]:
            r["first"][5]="¥149 "+p
            self.assertEqual(run()["latest"][0]["state"],"hold")
        r["first"][7]=True
        self.assertFalse(run()["reviews"])

    def test_public_data(self):
        link="https://detail.tmall.com/item.htm?id=002&skuId=0002"
        self.assertEqual(validated(link,False),link)
        for url in (link+"&other=3",link+"&id=88",link+"&sku_id=33"):
            with self.assertRaises(ValueError):
                validated(url,False)
        with self.assertRaises(ValueError):
            validated("https://example.org/unknown",True)
        url="https://example.org/demo"
        rows=[dict(name="模拟鞋",sku="demo",feedback=[dict(text=t,version="黑 42") for t in
              ["物流不错","鞋底偏硬，客服很好","鞋底偏硬","京豆有用"]])]
        page=dict(imported(url,rows),path="local",url=url,ids=["x"])
        doc=combine([page])
        self.assertEqual(select([doc],[],["偏硬"],5)["review_matches"],1)
        self.assertNotIn("客服",str(doc["reviews"]))

    def test_haina_missing_and_preview(self):
        jobs=[dict(tool="search",query="模拟商品")]
        offline=Mock()
        with patch.dict(haina.os.environ,{},clear=True):
            self.assertEqual(haina.run(jobs, online=True, fetch=offline)["results"][0]["state"],"no_key")
        self.assertEqual(haina.run(jobs, fetch=offline)["calls"],0)
        offline.assert_not_called()
        with self.assertRaises(ValueError):
            haina.plan([dict(tool="search",query="https://example.org/")])

    @patch.dict(haina.os.environ,{"HAINA_API_KEY":"synthetic-only"})
    def test_haina_batch(self):
        jobs=[dict(tool=t,query="模拟商品") for t in haina.ROUTES]
        def fake(tool,q,key):
            if tool in ("search","deals"):
                return dict(error_code=0,data=dict(rows=[dict(title=q,price="100",url="https://example.org/?token=abc")]))
            return dict(success=True,search_result=[dict(entity_name=q)])
        a=haina.run(jobs+jobs,online=True,fetch=fake,pause=Mock())
        self.assertEqual((a["calls"],a["mode"],a["estimated_cny_before_allowance"]),(5,"leads_only","0.027"))
        self.assertNotIn("token=abc", str(a))
        self.assertNotIn("synthetic-only", str(a))
        b=haina.run(jobs,online=True,previous=a,fetch=Mock())
        self.assertEqual((b["calls"],b["cache_hits"]),(0,5))
        c=haina.run(jobs,online=True,limit=1,fetch=fake)
        self.assertEqual((c["calls"],c["results"][1]["state"]),(1,"limit"))

    @patch.dict(haina.os.environ,{"HAINA_API_KEY":"synthetic-only"})
    def test_haina_stop(self):
        jobs=[dict(tool=t,query="模拟商品") for t in haina.ROUTES]
        for code in (301,401,403,429):
            fake=Mock(side_effect=HTTPError("local",code,"test",{},None))
            doc=haina.run(jobs,online=True,fetch=fake)
            self.assertEqual((doc["calls"],doc["results"][-1]["state"]),(1,"stopped"))
        bad=haina.run(jobs,online=True,fetch=lambda *args:dict(error_code=10,data=dict(rows=[])))
        self.assertEqual(bad["results"][0]["state"],"unverified")

    def test_documents_and_cli(self):
        for f in SKILL.rglob("*.md"):
            text=f.read_text(encoding="utf-8")
            for link in re.findall(r"\]\(([^)]+)\)",text):
                self.assertTrue(link.startswith("https:") or (f.parent/link).is_file(),link)
        def example(name):
            text=(SKILL/"references"/name).read_text(encoding="utf8")
            return json.loads(re.findall(r"\x60{3}json\n(.*?)\n\x60{3}",text,re.S)[-1])
        doc=example("batch.md")
        doc.update(example("decision.md"))
        with TemporaryDirectory() as folder:
            root=Path(folder)
            (root/"input.json").write_text(json.dumps(doc),encoding="utf8")
            subprocess.run([sys.executable,"-B","-S",str(S/"decision.py"),"input.json","out.json",
                            "--as-of","2026-12-20T10:15:00+08:00"],cwd=root,check=True,capture_output=True)
            out=json.loads((root/"out.json").read_text(encoding="utf8"))
            self.assertEqual(out["ranking"][0]["total_cny"],"185.00")
            self.assertIsNone(out["eligible_first"])
            self.assertFalse(out["ranking"][0]["issues"])

if __name__=="__main__":
    unittest.main()
