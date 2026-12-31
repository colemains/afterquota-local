"""Run the scheduler with synthetic local work and actual on-disk queues."""
import json
import subprocess
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor

from afterquota import tools, transfer
from afterquota.engine import Engine
from afterquota.schedule import next_due, normalize
from afterquota.server import Service
from afterquota.store import Store
from afterquota.verify import verify

SIGNAL = dict(title="Review",kind="reminder",prompt="Ready",mode="event",event="signal",topic="test.done")
NOTE = dict(title="Find",kind="search",prompt="harbor",mode="event",event="note")
TIMER = dict(title="Timer",kind="reminder",prompt="Scheduled",mode="interval",minutes=60)


class Scheduling(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = Store(temp.name)
        self.engine = Engine(self.store, 8)
        self.addCleanup(self.engine.close)
        self.api = Service(self.engine)

    def cli(self,*args):
        return json.loads(subprocess.check_output(
            [sys.executable,"-m","afterquota","--home",str(self.store.home),*args],timeout=40))

    def test_concurrency_check_uses_only_temporary_data(self):
        self.store.save(TIMER)
        before = self.store.snapshot()
        result = self.cli("verify")
        self.assertEqual(result["result"],"PASS")
        for key in ("active_timers","overlapping_jobs","worker_threads","verified_searches","next_runs_scheduled"):
            self.assertEqual(result[key],8)
        self.assertEqual(before,self.store.snapshot())

    def test_maximum_workers_overlap(self):
        self.assertEqual(verify(16)["overlapping_jobs"],16)

    def test_manual_batch_uses_pool_and_leaves_timers_alone(self):
        barrier = threading.Barrier(8,timeout=10)
        class Local(Store):
            def search(self,query,limit=5):
                barrier.wait()
                return super().search(query,limit)
        store = Local(self.store.home)
        ids = [store.save(dict(TIMER,kind="search",title=str(i))) for i in range(8)]
        due = [j["due"] for j in store.snapshot()["jobs"]]
        requests = store.request_runs(ids)
        Engine(store,8).run_requested(requests)
        self.assertEqual([store.run(r["id"])["status"] for r in requests],["ok"]*8)
        self.assertEqual([j["due"] for j in store.snapshot()["jobs"]],due)

    def test_startup_files_preserve_worker_count(self):
        from scripts.login_service import render
        import plistlib
        root = self.store.home
        for n in (1,8,16):
            _,plist = render("darwin",root,"python3",root,n)
            self.assertEqual(plistlib.loads(plist)["ProgramArguments"][-2:],["--workers",str(n)])
            _,unit = render("linux",root,"python3",root,n)
            self.assertIn(f"--no-open --workers {n}\n",unit.decode())
        with self.assertRaises(ValueError):
            render("linux",root,"python3",root,"8 --home /tmp/x")

    def test_event_validation_and_preview(self):
        preview = self.api.request("schedule-preview",dict(spec=SIGNAL))
        self.assertEqual(preview["times"],[])
        self.assertEqual(preview["topic"],"test.done")
        self.assertIsNone(next_due(normalize(NOTE),1))
        self.assertEqual(tools.use(self.store,"preview_schedule",NOTE)["event"],"note")
        for bad in (dict(SIGNAL,event="shell"),dict(NOTE,topic="misplaced"),dict(SIGNAL,minutes=1),
                    dict(SIGNAL,kind="feed",url="https://example.org/rss"),
                    dict(NOTE,kind="ollama",model="local",url="https://example.org/rss")):
            with self.assertRaises(ValueError):
                tools.validate(bad)
        for bad in (None,1,{},True,"","a"*65,"abc def","../secret","a;echo","a|b","a\nb"):
            with self.assertRaises(ValueError):
                self.store.emit(bad)
            with self.assertRaises(ValueError):
                normalize(dict(SIGNAL,topic=bad))

    def test_match_only_active_signal_no_fallback_timer(self):
        self.store.add_tasks([SIGNAL,dict(SIGNAL,topic="Test.done"),NOTE,TIMER])
        self.store.save(SIGNAL,False)
        self.assertEqual(self.store.health()["active_timers"],1)
        self.assertEqual(self.store.health()["active_events"],3)
        self.assertIsNone(self.store.claim())
        self.assertEqual(self.cli("tasks","emit","other"),[])
        records = self.cli("tasks","emit","test.done")
        self.assertEqual(len(records),1)
        self.assertTrue(records[0]["created"])
        self.assertFalse(self.api.request("signal",dict(topic="test.done"))[0]["created"])
        self.assertEqual(self.cli("tick")["run_ids"],[records[0]["id"]])
        self.assertEqual(self.store.run(records[0]["id"])["cause"],"event")
        self.assertIsNone(self.store.claim())

    def test_save_and_import_trigger_only_new_documents(self):
        jobs = self.store.add_tasks([NOTE,dict(NOTE,event="chat"),dict(NOTE,event="document")])
        note = dict(title="A",body="harbor marker")
        self.api.request("note",note)
        tickets = Engine(self.store).tick()
        self.assertEqual(len(tickets),2)
        for rid in tickets:
            self.assertIn("harbor marker",self.store.run(rid)["result"])
        self.api.request("note",note)
        self.assertEqual(self.store.health()["queued"],0)
        self.api.request("save-chat",note)
        self.assertEqual(len(Engine(self.store).tick()),2)
        batch = {"documents":[transfer.document(str(i),"harbor","Claude") for i in range(50)]}
        self.store.restore(batch)
        self.assertEqual(len(Engine(self.store).tick()),2)
        self.store.restore(batch)
        self.assertEqual(self.store.health()["queued"],0)
        self.assertEqual([len(self.store.history(j["id"])) for j in jobs],[1,2,3])
        self.assertTrue(all(j["state"]=="active" and j["due"] is None for j in self.store.snapshot()["jobs"]))

    def test_restore_transaction_and_paused_round_trip(self):
        self.store.save(NOTE)
        with self.assertRaises(ValueError):
            self.store.restore({"documents":[transfer.document("A","harbor","Note")],"tasks":[{}]})
        self.assertEqual(self.store.docs(),[])
        self.assertEqual(self.store.health()["queued"],0)
        self.store.save(SIGNAL)
        self.store.restore({"documents":[transfer.document("A","harbor","Note")]})
        data = transfer.parse(transfer.export(self.store),"workspace.aqlocal.json")
        copy = Store(self.store.home/"copy")
        copy.restore(data)
        self.assertEqual(copy.health()["paused"],2)
        self.assertEqual(copy.health()["queued"],0)
        self.assertEqual(copy.emit("test.done"),[])
        for j in copy.snapshot()["jobs"]:
            copy.action(j["id"],"resume")
        self.assertEqual(len(copy.emit("test.done")),1)

    def test_one_pending_per_cause_durable_never_overlaps(self):
        job = self.store.save(SIGNAL)
        with ThreadPoolExecutor(8) as pool:
            many = list(pool.map(lambda _: self.store.emit("test.done")[0],range(16)))
        self.assertEqual(sum(r["created"] for r in many),1)
        first = self.store.claim()
        self.assertEqual(first[0],many[0]["id"])
        event = self.store.emit("test.done")[0]["id"]
        manual = self.store.request_runs([job])[0]["id"]
        self.assertNotEqual(event,manual)
        self.assertIsNone(self.store.claim())
        row, = self.store.snapshot()["jobs"]
        self.assertEqual((row["running_id"],row["queued_id"],row["event_id"]),(first[0],manual,event))
        self.store.clear_runs()
        self.assertEqual(self.store.health()["queued"],2)
        self.assertEqual(Engine(Store(self.store.home),8).tick(),[event,manual])
        self.assertEqual(self.store.run(first[0])["status"],"interrupted")
        self.assertEqual([self.store.run(i)["cause"] for i in (event,manual)],["event","manual"])

    def test_cancel_pause_and_resume(self):
        job = self.store.save(SIGNAL)
        rid = self.store.emit("test.done")[0]["id"]
        manual = self.store.request_runs([job])[0]["id"]
        self.store.cancel_request(rid)
        self.assertEqual(self.store.run(manual)["status"],"queued")
        event = self.store.emit("test.done")[0]["id"]
        self.store.action(job,"pause")
        self.assertEqual(self.store.emit("test.done"),[])
        for i in (event,manual):
            self.assertEqual(self.store.run(i)["status"],"cancelled")
        self.store.action(job,"resume")
        self.assertIsNone(self.store.claim())
        self.assertEqual(len(self.store.emit("test.done")),1)

    def test_upgrade_keeps_waiting_manual_requests(self):
        job = self.store.save(TIMER)
        rid = self.store.request_runs([job])[0]["id"]
        with self.store.db(True) as db:
            db.execute("DROP INDEX queued_by_cause")
            db.execute("CREATE UNIQUE INDEX one_queued ON runs(job) WHERE status='queued'")
        upgraded = Store(self.store.home)
        self.assertEqual(upgraded.request_runs([job])[0]["id"],rid)
        signal = upgraded.save(SIGNAL)
        upgraded.request_runs([signal])
        upgraded.emit("test.done")
        self.assertEqual(upgraded.health()["queued"],3)

    def test_mcp_events_require_review_and_no_emit_tool(self):
        result = tools.use(self.store,"create_schedule",SIGNAL)
        self.assertTrue(result["review_required"])
        self.assertEqual(self.store.emit("test.done"),[])
        self.assertNotIn("emit",{t["name"] for t in tools.Session(self.store).tools})
        with self.assertRaises(ValueError):
            tools.use(self.store,"emit",{"topic":"test.done"})
