"""Manual requests, persistence and sub-hour timing, using synthetic input only."""
import json
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from afterquota import tools
from afterquota.engine import Engine, ownership
from afterquota.schedule import next_due, normalize
from afterquota.server import Service
from afterquota.store import Store

TIMER = dict(title="Offline timer",prompt="Test reminder",kind="reminder",mode="interval",minutes=10)


class OnDemand(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = Store(temp.name)
        self.job = self.store.save(TIMER)
        self.engine = Engine(self.store,1)
        self.addCleanup(self.engine.close)
        self.api = Service(self.engine)

    def job_state(self):
        return next(r for r in self.store.snapshot()["jobs"] if r["id"]==self.job)

    def wait_for(self,ids):
        deadline = time.monotonic()+10
        while time.monotonic()<deadline:
            if all(self.store.run(r)["status"]=="ok" for r in ids):
                return
            time.sleep(.02)
        self.fail([self.store.run(r)["status"] for r in ids])

    def cli(self,*args):
        return json.loads(subprocess.check_output([sys.executable,"-m","afterquota","--home",str(self.store.home),
                                                  "tasks",*map(str,args)],text=True,timeout=30))

    def test_second_intervals_and_phase(self):
        for n in (1,5,15,37,60,90,900,31536000):
            raw = dict(TIMER,seconds=n)
            del raw["minutes"]
            s = tools.validate(raw)
            self.assertEqual(next_due(s,100),100+n)
            self.assertEqual(next_due(s,100+n*5,100),100+n*6)
            if n%60==0:
                self.assertEqual(s["minutes"],n//60)
        for bad in (0,False,"5",1.2,31536001):
            with self.assertRaises(ValueError):
                normalize(dict(raw,seconds=bad))
        with self.assertRaises(ValueError):
            normalize(dict(TIMER,seconds=1))
        for kind in ("ollama","feed"):
            with self.assertRaises(ValueError):
                normalize(dict(raw,seconds=59,url="https://example.org/a.xml",model="abc",kind=kind))
        self.assertEqual(normalize(dict(raw,seconds=60,kind="feed",url="https://example.org/a.xml"))["minutes"],1)

    def test_twelve_immediate_runs_do_not_move_due_date(self):
        next_time = self.job_state()["due"]
        self.engine.start()
        ids = []
        for _ in range(12):
            run = self.api.request("action",{"id":self.job,"action":"run"})
            ids.append(run["id"])
            self.wait_for([run["id"]])
        self.assertEqual(len(set(ids)),12)
        self.assertEqual(self.job_state()["due"],next_time)
        self.assertTrue(all(r["cause"]=="manual" for r in self.store.history(self.job)))

    def test_batch_queues_while_busy_and_cancels_one(self):
        started = threading.Event()
        permit = threading.Event()
        def slow(*args):
            started.set()
            permit.wait(12)
            return "offline",()
        extra = self.store.save(dict(TIMER,title="Other"))
        with patch("afterquota.engine.execute",side_effect=slow):
            self.engine.start()
            try:
                first = self.api.request("action",dict(id=self.job,action="run"))
                self.assertTrue(started.wait(4))
                pending,other = self.api.request("run-active",dict(jobs=[self.job,extra]))
                duplicate = self.api.request("action",dict(id=self.job,action="run"))
                self.assertFalse(duplicate["created"])
                self.assertEqual(duplicate["id"],pending["id"])
                self.assertEqual(self.job_state()["running_id"],first["id"])
                self.assertEqual(self.job_state()["queued_id"],pending["id"])
                self.assertEqual(self.store.health()["queued"],2)
                self.api.request("cancel-run",dict(id=other["id"]))
                self.assertEqual(self.store.run(other["id"])["status"],"cancelled")
                with self.assertRaises(ValueError):
                    self.store.cancel_request(first["id"])
            finally:
                permit.set()
            self.wait_for([first["id"],pending["id"]])
            self.assertEqual(self.store.health()["queued"],0)

    def test_many_submitters_and_one_claim(self):
        with ThreadPoolExecutor(8) as pool:
            records = list(pool.map(lambda _:self.store.request_runs([self.job])[0],range(12)))
            self.assertEqual(len({r["id"] for r in records}),1)
            self.assertEqual(sum(r["created"] for r in records),1)
            claims = list(pool.map(lambda _:self.store.claim(),range(10)))
        self.assertEqual(sum(t is not None for t in claims),1)

    def test_atomic_selection_and_pause(self):
        other = self.store.save(TIMER,False)
        for selection in ([self.job,other],[self.job,2000],[],[False],None,"all"):
            with self.assertRaises(ValueError):
                self.api.request("run-active",{"jobs":selection})
        self.assertEqual(self.store.health()["queued"],0)
        rid = self.store.request_runs([self.job])[0]["id"]
        with self.assertRaises(ValueError):
            self.store.save(dict(TIMER,prompt="Updated"),job=self.job)
        self.store.action(self.job,"pause")
        self.assertEqual(self.store.run(rid)["status"],"cancelled")
        self.assertIsNone(self.store.claim())
        self.assertEqual(self.job_state()["state"],"paused")

    def test_recovery_and_history_cleanup_keep_waiting_requests(self):
        self.store.request_runs([self.job])
        running = self.store.claim()
        later = self.store.request_runs([self.job])[0]["id"]
        self.store.clear_runs()
        restarted = Store(self.store.home)
        self.assertEqual(Engine(restarted).tick(),[later])
        self.assertEqual(restarted.run(running[0])["status"],"interrupted")
        self.assertEqual(restarted.run(later)["status"],"ok")
        self.assertFalse(Engine(restarted).tick())

    def test_timer_and_manual_are_independent_and_never_overlap(self):
        self.store.save(TIMER,job=self.job,now=10)
        rid = self.store.request_runs([self.job],now=609)[0]["id"]
        self.assertEqual(self.store.claim(now=610)[0],rid)
        self.assertIsNone(self.store.claim(now=611))
        self.assertEqual(self.job_state()["due"],610)
        self.store.finish(rid,self.job,"ok","done")
        timer = self.store.claim(now=612)
        self.assertEqual(self.store.run(timer[0])["scheduled"],610)
        self.assertEqual(self.job_state()["due"],1210)

    def test_cli_inline_and_queue_only(self):
        active = self.store.save(dict(TIMER,title="Second"))
        self.store.save(TIMER,enabled=False)
        self.assertEqual(self.cli("run",self.job)[0]["status"],"ok")
        self.assertEqual({x["job"] for x in self.cli("run","--all-active")},{self.job,active})
        item = self.cli("run","--queue-only",self.job)[0]
        self.assertEqual(item["status"],"queued")
        self.assertEqual(self.cli("cancel",item["id"])["status"],"cancelled")
        with ownership(self.store.home):
            queued = self.cli("run",active)[0]
            self.assertEqual(queued["status"],"queued")
        self.assertEqual(Engine(self.store).tick(),[queued["id"]])

    def test_mcp_requires_explicit_active_task_permission(self):
        allowed = tools.Session(self.store,[self.job])
        disabled = tools.Session(self.store)
        def send(session,method,**params):
            return session.process(dict(jsonrpc="2.0",id=1,method=method,params=params))
        for session in (disabled,allowed):
            send(session,"initialize",protocolVersion="2025-11-25")
            session.process(dict(jsonrpc="2.0",method="notifications/initialized"))
        def run(session,job):
            return send(session,"tools/call",name="run_schedule",arguments={"id":job})
        self.assertIn("error",run(disabled,self.job))
        self.assertTrue(run(allowed,self.job+1)["result"]["isError"])
        self.assertTrue(run(allowed,True)["result"]["isError"])
        ack = run(allowed,self.job)
        self.assertFalse(ack["result"]["isError"])
        self.assertNotIn(TIMER["prompt"],json.dumps(ack))
        self.assertEqual(self.store.health()["queued"],1)
        self.store.action(self.job,"pause")
        self.assertTrue(run(allowed,self.job)["result"]["isError"])
        self.assertEqual(self.store.health()["queued"],0)
