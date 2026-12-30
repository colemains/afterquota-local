import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile
from afterquota import transfer,model
from afterquota.engine import Engine,references
from afterquota.server import Service
from afterquota.store import Store


def node(role,text,parent=None,**extra):
    return {"parent":parent,"message":{"author":{"role":role},"content":{"parts":[text]},**extra}}


CHAT = {"title":"Climbing plans","current_node":"final","mapping":{
    "root":node("system","system message"),"a":node("user","Choose basalt","root"),
    "other":node("user","abandoned branch","root"),
    "b":node("assistant","internal","a",channel="analysis"),
    "c":node("assistant","tool payload","b",recipient="tool"),
    "d":node("user","hidden text","c",metadata={"is_visually_hidden_from_conversation":True}),
    "final":node("assistant","Good plan","d",channel="final")}}
CLAUDE = {"name":"Other project","chat_messages":[
    {"sender":"human","content":[{"type":"text","text":"Granite and slate"}]},
    {"sender":"assistant","content":[{"type":"thinking","thinking":"hidden"},{"type":"text","text":"visible only"}]}]}
TASK = dict(title="Check",prompt="basalt",kind="search",mode="daily",time="09:00",tz="UTC")
ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT/"examples"/"start.aqlocal.json"


def packed(files):
    out = io.BytesIO()
    with ZipFile(out,"w") as z:
        for name,obj in files.items():
            z.writestr(name,json.dumps(obj))
    return out.getvalue()


def parse(items,replies=False):
    return transfer.parse(json.dumps(items).encode(),"conversations.json",replies)


class Portability(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.s = Store(tmp.name)
        self.engine = Engine(self.s)
        self.addCleanup(self.engine.close)
        self.service = Service(self.engine)

    def test_chatgpt_active_branch(self):
        self.assertEqual(parse([CHAT])["documents"][0]["body"],"You · Choose basalt")
        self.assertEqual(parse([CHAT],True)["documents"][0]["body"],"You · Choose basalt\n\nAssistant · Good plan")

    def test_claude_blocks(self):
        self.assertEqual(parse([CLAUDE])["documents"][0]["body"],"You · Granite and slate")
        result = parse([CLAUDE],True)["documents"][0]["body"]
        self.assertIn("visible only",result)
        self.assertNotIn("hidden",result)

    def test_broken_parent(self):
        for parent in ("f","oops"):
            with self.assertRaises(ValueError):
                parse([{"mapping":{"f":node("user","bad",parent)},"current_node":"f"}])

    def test_flat_export(self):
        raw = [{"role":"user","content":"hey"},{"role":"assistant","content":"hello"}]
        self.assertEqual(parse(raw)["documents"][0]["body"],"You · hey")

    def test_zip_shards(self):
        data = packed({"conversations-001.json":[CHAT],"data/conversations_002.json":[CLAUDE],
                       "../ignore.json":[CHAT],"account.json":{"email":"ignore"}})
        path = self.s.home/"test.zip"
        path.write_bytes(data)
        b = transfer.parse(path,path.name)
        self.assertEqual(len(b["documents"]),2)
        self.assertNotIn("ignore",str(b))
        self.assertFalse((path.parent/"data").exists())

    def test_reject_unknown(self):
        for data,name in [(b"{}","file.json"),(b"[]","file.json"),(b"{}","config.dat"),(packed({"account.json":{}}),"account.zip")]:
            with self.assertRaises(ValueError):
                transfer.parse(data,name)

    def test_zip_budget(self):
        data = packed({"conversations.json":[CHAT]})
        with patch("afterquota.transfer.MAX_JSON",10),self.assertRaises(ValueError):
            transfer.parse(data,"data.zip")

    def test_review_and_selection(self):
        s = self.service
        v = s.stage(json.dumps([CHAT,CLAUDE]).encode(),"chats.json",False)
        self.assertEqual(self.s.docs(),[])
        self.assertEqual(s.request("inspect",{"key":v["key"],"index":0})["title"],CHAT["title"])
        with self.assertRaises(ValueError):
            s.commit({"key":v["key"],"documents":[2]})
        p = {"key":v["key"],"documents":[1]}
        self.assertEqual(s.commit(p)["documents"],1)
        with self.assertRaises(ValueError):
            s.commit(p)
        self.assertTrue(self.s.search("slate"))
        self.assertFalse(self.s.search("basalt"))

    def test_preview_expiry(self):
        v = self.service.stage(b"Text","notes.md",False)
        with patch("afterquota.server.time.monotonic",return_value=10**12),self.assertRaises(ValueError):
            self.service.commit({"key":v["key"],"documents":[0]})

    def test_dedup_and_forget(self):
        batch = parse([CLAUDE])
        self.s.restore(batch)
        self.assertEqual(self.s.restore(batch)["documents"],0)
        self.s.delete_doc(self.s.docs()[0]["id"])
        self.assertFalse(self.s.search("granite"))
        self.assertEqual(self.s.restore(batch)["documents"],1)

    def test_rollback(self):
        with self.assertRaises(ValueError):
            self.s.restore(dict(parse([CHAT]),tasks=[TASK,dict(TASK,kind="run_command")]))
        self.assertFalse(self.s.docs())
        self.assertFalse(self.s.snapshot()["jobs"])

    def test_roundtrip(self):
        self.s.set_profile("Keep it short.")
        self.s.restore(parse([CHAT,CLAUDE]))
        j = self.s.save(TASK)
        rid,*_ = self.s.claim(j)
        self.s.finish(rid,j,"ok","Never export this run")
        raw = transfer.export(self.s)
        self.assertNotIn(b"Never export",raw)
        with tempfile.TemporaryDirectory() as home:
            b = Store(home)
            pkg = transfer.parse(raw,"data.aqlocal.json")
            b.restore(pkg)
            self.assertEqual(b.profile(),"")
            self.assertEqual(b.snapshot()["jobs"][0]["state"],"paused")
            self.assertIsNone(b.claim(now=9999999999))
            self.assertEqual(b.restore(pkg,True),{"documents":0,"tasks":0})
            self.assertEqual(transfer.export(b),raw)
            self.assertIn("basalt",references(b,"basalt")[0])

    def test_selective_export(self):
        self.s.restore(parse([CHAT]))
        self.s.set_profile("Instructions")
        self.s.save(TASK)
        raw = transfer.export(self.s,False,True,False)
        self.assertNotIn(b"Instructions",raw)
        self.assertEqual(json.loads(raw)["documents"],[])

    def test_data_only(self):
        data = {"format":transfer.FORMAT,"tasks":[dict(TASK,command="should never run")]}
        self.assertNotIn("command",parse(data)["tasks"][0])

    def test_long_search(self):
        self.s.restore(transfer.parse(("notes "*310+" Reykjavík").encode(),"café.txt"))
        self.assertIn("Reykjavík",self.s.search('("reykjavik") OR* !!')[0]["passage"])
        self.assertEqual(self.s.search("**?"),[])


class Compile(unittest.TestCase):
    def cli(self,home,*args):
        return subprocess.run([sys.executable,"-m","afterquota","--home",str(home),*map(str,args)],
                              cwd=ROOT,capture_output=True,text=True,timeout=15)

    def test_compile_reviewed_package(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"Modelfile"
            r = self.cli(tmp,"compile",EXAMPLE,path,"--include-documents")
            self.assertEqual(r.returncode,0,r.stderr)
            text = path.read_text("utf-8")
            self.assertIn("Atlas pilot",text)
            self.assertNotIn("Focus break",text)
            self.assertIn("Give a brief answer",text)
            self.assertIn("FROM qwen3:4b",text)
            self.assertNotEqual(self.cli(tmp,"compile",EXAMPLE,path).returncode,0)
            self.assertEqual(text,path.read_text("utf-8"))

    def test_no_implicit_pins(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"Modelfile"
            r = self.cli(tmp,"compile",EXAMPLE,path)
            self.assertEqual(r.returncode,0,r.stderr)
            self.assertNotIn("Atlas pilot",path.read_text("utf-8"))

    def test_no_silent_truncation(self):
        with self.assertRaises(ValueError):
            model.recipe("qwen3:4b","",[dict(title="Note",body="X"*6001)])

    def test_cli_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"out.aqlocal.json"
            for args in [("import",EXAMPLE),("import",EXAMPLE,"--save","--apply-profile"),("export",path)]:
                r = self.cli(tmp,*args)
                self.assertEqual(r.returncode,0,r.stderr)
            state = json.loads(self.cli(tmp,"status").stdout)
            self.assertEqual(state["active"],0)
            self.assertEqual(state["tasks"],3)
            self.assertIn("spare laptop",self.cli(tmp,"ask","Atlas").stdout)
            self.assertEqual(transfer.parse(path,path.name),transfer.parse(EXAMPLE,EXAMPLE.name))
