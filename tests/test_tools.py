import json
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from afterquota import tools
from afterquota.engine import Engine, ownership
from afterquota.schedule import normalize
from afterquota.store import Store

TASK = dict(title="Offline",kind="reminder",mode="interval",minutes=1,prompt="Check local backups.")


class SchedulingTools(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(tmp.name)

    def cli(self,*args,stdin=None):
        run = subprocess.run([sys.executable,"-m","afterquota","--home",str(self.store.home),*args],
                             input=stdin,text=True,capture_output=True,timeout=30)
        self.assertEqual(run.returncode,0,run.stderr)
        return json.loads(run.stdout)

    def test_250_simultaneous_timers_survive_restart_and_drain(self):
        jobs = [dict(TASK,title=f"Task {i}",minutes=60) for i in range(250)]
        s = self.store
        added = s.add_tasks(jobs,now=int(time.time())-3605)
        self.assertEqual(s.health()["active"],250)
        self.assertFalse(any(j["created"] for j in s.add_tasks(jobs)))
        self.assertEqual(s.health()["due"],250)
        restarted = Store(s.home)
        runs = Engine(restarted,4).tick()
        self.assertEqual(len(set(runs)),250)
        self.assertEqual(s.snapshot()["completed"],250)
        self.assertEqual(len(s.snapshot()["runs"]),100)
        self.assertEqual(s.history(added[0]["id"])[0]["preview"],TASK["prompt"])
        self.assertEqual(Engine(s).tick(),[])
        self.assertEqual(s.health()["active"],250)

    def test_continuous_scheduler_and_liveness(self):
        e = Engine(self.store,3)
        self.store.add_tasks([dict(TASK,title=str(i)) for i in range(15)],now=int(time.time())-61)
        e.start()
        try:
            end = time.monotonic()+10
            while time.monotonic()<end and self.store.snapshot()["completed"]<15:
                time.sleep(.05)
            self.assertTrue(self.store.health()["recent_heartbeat"])
            self.assertEqual(self.store.snapshot()["completed"],15)
        finally:
            e.close()
        self.assertFalse(self.store.health()["recent_heartbeat"])

    def test_atomic_validation_and_duplicate_race(self):
        with self.assertRaises(ValueError):
            self.store.add_tasks([TASK,dict(TASK,minutes=0)])
        self.assertEqual(self.store.health()["active"],0)
        with ThreadPoolExecutor(4) as pool:
            results = list(pool.map(lambda _: self.store.add_tasks([TASK])[0],range(8)))
        self.assertEqual(sum(j["created"] for j in results),1)
        self.assertEqual(len({j["id"] for j in results}),1)

    def test_month_end_and_leap_day(self):
        spec = dict(title="Monthly",kind="reminder",prompt="Review",mode="monthly",day=31,time="15:30")
        due = tools.preview(normalize(spec),int(datetime.fromisoformat("2028-01-05T00:00:00+00:00").timestamp()))
        self.assertEqual([t[:10] for t in due["times"]],["2028-01-31","2028-02-29","2028-03-31"])
        for n in (0,True,32):
            with self.assertRaises(ValueError):
                normalize(dict(spec,day=n))

    def test_commands_from_stdin_and_file(self):
        self.assertEqual(len(self.cli("tasks","preview","-",stdin=json.dumps(TASK))[0]["times"]),3)
        self.assertEqual(self.cli("tasks","list"),[])
        path = self.store.home/"batch.json"
        path.write_text(json.dumps([TASK,dict(TASK,title="Second")]),encoding="utf-8")
        self.assertEqual(len(self.cli("tasks","add",str(path))),2)
        self.cli("tasks","pause","1")
        old = self.cli("tasks","add","-",stdin=json.dumps(TASK))[0]
        self.assertFalse(old["created"])
        self.assertEqual(old["state"],"paused")
        self.cli("tasks","resume","1")
        self.assertEqual(self.cli("status")["active"],2)
        with self.store.db(True) as db:
            db.execute("UPDATE jobs SET due=1")
        ids = self.cli("tick")["run_ids"]
        self.assertEqual(len(ids),2)
        rid = self.cli("tasks","history","1")[0]["id"]
        self.assertEqual(self.cli("tasks","result",str(rid))["result"],TASK["prompt"])
        self.cli("tasks","delete","1")
        self.assertEqual(len(self.cli("tasks","list")),1)

    def test_tick_respects_ownership(self):
        with ownership(self.store.home),self.assertRaises(ValueError):
            Engine(self.store).tick()

    def test_real_mcp_subprocess(self):
        cfg = self.cli("mcp","--config")["mcpServers"]["afterquota-local"]
        def request(i,method,**params):
            obj = dict(jsonrpc="2.0",method=method,params=params)
            if i is not None:
                obj["id"] = i
            return json.dumps(obj)
        def call(i,name,args):
            return request(i,"tools/call",name=name,arguments=args)
        batch = [request(0,"tools/list"),request(1,"initialize",protocolVersion="2025-11-25",clientInfo={"name":"test","version":"1"},capabilities={}),
                 request(None,"notifications/initialized"),request(2,"tools/list"),call(3,"preview_schedule",TASK),
                 call(4,"create_schedule",TASK),call(5,"create_schedule",TASK),
                 call(6,"create_schedule",dict(TASK,kind="feed",url="https://example.org/news.xml")),
                 call(7,"create_schedule",dict(TASK,kind="ollama",model="sample:local")),
                 call(8,"scheduler_status",{}),call(9,"create_schedule",dict(TASK,kind="shell")),
                 call(10,"create_schedule",dict(TASK,minutes=False)),call(11,"read_memory",{}),
                 call(None,"create_schedule",dict(TASK,title="Notification")), "invalid", request(12,"ping")]
        reply = subprocess.run([cfg["command"],*cfg["args"]],cwd=self.store.home,input="\n".join(batch)+"\n",
                               capture_output=True,text=True,timeout=15,check=True)
        rows = {r["id"]:r for r in map(json.loads,reply.stdout.splitlines())}
        self.assertEqual(rows[0]["error"]["code"],-32002)
        self.assertEqual(rows[1]["result"]["protocolVersion"],"2025-11-25")
        self.assertEqual(len(rows[2]["result"]["tools"]),3)
        def value(i):
            return json.loads(rows[i]["result"]["content"][0]["text"])
        self.assertEqual(len(value(3)["times"]),3)
        self.assertEqual(value(4)["state"],"active")
        self.assertFalse(value(5)["created"])
        self.assertTrue(value(6)["review_required"])
        self.assertTrue(value(7)["review_required"])
        self.assertEqual(value(8)["active"],1)
        self.assertEqual(value(8)["paused"],2)
        for n in (9,10):
            self.assertTrue(rows[n]["result"]["isError"])
        self.assertEqual(rows[11]["error"]["code"],-32602)
        self.assertEqual(rows[None]["error"]["code"],-32700)
        self.assertEqual(rows[12]["result"],{})
        self.assertEqual(self.store.health()["tasks"],3)
        self.assertNotIn(TASK["prompt"],reply.stdout)

    def test_startup_file_generation(self):
        import plistlib
        from scripts.login_service import render
        home = Path(self.store.home)
        root = home/"My local project"
        path,agent = render("darwin",home,"/usr/bin/python3",root)
        data = plistlib.loads(agent)
        self.assertEqual(data["WorkingDirectory"],str(root))
        self.assertEqual(data["ProgramArguments"],["/usr/bin/python3","-m","afterquota","--no-open"])
        self.assertFalse(path.exists())
        path,unit = render("linux",home,"/opt/Python 3/bin/python3",root)
        self.assertIn(b'ExecStart="/opt/Python 3/bin/python3"',unit)
        self.assertFalse(path.exists())
