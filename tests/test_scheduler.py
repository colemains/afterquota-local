import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from unittest.mock import patch
from afterquota.engine import Engine, execute, ownership
from afterquota.schedule import next_due, normalize
from afterquota.store import Store

TASK = dict(title="Timer",prompt="Drink water",kind="reminder",mode="interval",minutes=1)
DAILY = dict(TASK,mode="daily",time="02:30",tz="America/New_York")


def stamp(iso):
    return int(datetime.fromisoformat(iso).timestamp())


class Timing(unittest.TestCase):
    def test_bad_inputs(self):
        for change in [dict(kind="shell"),dict(minutes=0),dict(minutes=True),dict(minutes=1.1),
                       dict(tz="../path"),dict(mode="weekly",days=[],time="09:00"),
                       dict(mode="once",date="2027-02-30",time="09:00"),dict(mode="daily",time="25:11")]:
            with self.subTest(change), self.assertRaises(ValueError):
                normalize({**TASK,**change})

    def test_interval_after_sleep(self):
        self.assertEqual(next_due(TASK,190,60),240)

    def test_spring_gap(self):
        t = next_due(normalize(DAILY),stamp("2027-03-14T01:50:00-05:00"))
        self.assertEqual(t,stamp("2027-03-14T03:00:00-04:00"))

    def test_autumn_repeat(self):
        spec = normalize(dict(DAILY,time="01:30"))
        first = next_due(spec,stamp("2027-11-07T01:00:00-04:00"))
        self.assertEqual(first,stamp("2027-11-07T01:30:00-04:00"))
        self.assertEqual(next_due(spec,first),stamp("2027-11-08T01:30:00-05:00"))

    def test_weekly(self):
        spec = normalize(dict(DAILY,mode="weekly",days=[0,2,2],time="10:15"))
        self.assertEqual(spec["days"],[0,2])
        self.assertEqual(next_due(spec,stamp("2027-01-04T11:00:00-05:00")),stamp("2027-01-06T10:15:00-05:00"))

    def test_once(self):
        spec = normalize(dict(DAILY,mode="once",date="2027-01-04"))
        due = next_due(spec,stamp("2027-01-01T00:00:00+00:00"))
        self.assertIsNone(next_due(spec,due))


class Storage(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.s = Store(self.temp.name)

    def test_fifty_active_schedules(self):
        for i in range(50):
            self.s.save(dict(TASK,title=f"Task {i}"),now=1000)
        self.assertEqual(len(self.s.snapshot()["jobs"]),50)
        e = Engine(self.s,4)
        try:
            deadline = time.monotonic()+20
            while self.s.snapshot()["completed"]<50 and time.monotonic()<deadline:
                for _ in range(4):
                    e.dispatch(now=1060)
                time.sleep(.01)
        finally:
            e.close()
        snap = Store(self.temp.name).snapshot()
        self.assertEqual(snap["completed"],50)
        self.assertEqual(len({r["job"] for r in snap["runs"]}),50)
        self.assertTrue(all(j["due"]==1120 and j["state"]=="active" for j in snap["jobs"]))

    def test_claim_race(self):
        self.s.save(TASK,now=100)
        with ThreadPoolExecutor(8) as pool:
            claims = list(pool.map(lambda _: self.s.claim(now=160),range(16)))
        self.assertEqual(sum(t is not None for t in claims),1)
        self.assertIsNone(self.s.claim(now=225))

    def test_pause_resume_delete(self):
        j = self.s.save(TASK)
        self.s.action(j,"pause")
        self.assertIsNone(self.s.claim(now=int(time.time())+120))
        self.s.action(j,"resume")
        self.assertIsNotNone(self.s.snapshot()["jobs"][0]["due"])
        self.s.action(j,"delete")
        self.assertEqual(self.s.snapshot()["jobs"],[])

    def test_no_replay_after_crash(self):
        j = self.s.save(TASK,now=1000)
        rid,*_ = self.s.claim(now=1060)
        s = Store(self.temp.name)
        s.recover()
        self.assertEqual(s.run(rid)["status"],"interrupted")
        self.assertIsNone(s.claim(now=1061))
        self.assertEqual(s.claim(now=2000)[1],j)
        self.assertEqual(s.snapshot()["jobs"][0]["due"],2020)

    def test_one_shot_finishes(self):
        now = stamp("2027-01-01T00:00:00+00:00")
        j = self.s.save(dict(DAILY,mode="once",date="2027-01-02"),now=now)
        rid,*_ = self.s.claim(now=now+86400*3)
        self.s.finish(rid,j,"ok","done")
        self.assertEqual(self.s.snapshot()["jobs"][0]["state"],"finished")
        self.assertIsNone(self.s.claim(now=now+86400*4))

    def test_manual_preserves_timer(self):
        j = self.s.save(TASK,now=100)
        rid,*_ = self.s.claim(j,now=120)
        with self.assertRaises(ValueError):
            self.s.action(j,"delete")
        self.s.finish(rid,j,"ok","done")
        self.assertEqual(self.s.snapshot()["jobs"][0]["due"],160)
        self.assertEqual(self.s.run(rid)["result"],"done")
        self.s.action(j,"delete")
        with self.assertRaises(ValueError):
            self.s.run(rid)

    def test_worker_limit(self):
        gate = threading.Event()
        e = Engine(self.s,1)
        j = self.s.save(TASK,now=10)
        with patch("afterquota.engine.execute",side_effect=lambda *_: (gate.wait(2) and "ok",())):
            try:
                e.dispatch(j)
                with self.assertRaises(ValueError):
                    e.dispatch(j)
            finally:
                gate.set()
                e.close()
        self.assertEqual(self.s.snapshot()["completed"],1)

    def test_real_clock(self):
        self.s.save(TASK,now=int(time.time())-59)
        e = Engine(self.s)
        e.start()
        try:
            deadline = time.monotonic()+5
            while not self.s.snapshot()["completed"] and time.monotonic()<deadline:
                time.sleep(.1)
        finally:
            e.close()
        self.assertEqual(self.s.snapshot()["runs"][0]["preview"],TASK["prompt"])

    def test_single_owner(self):
        with ownership(self.s.home):
            with self.assertRaises(ValueError), ownership(self.s.home):
                self.fail()

    def test_bounded_history(self):
        j = self.s.save(TASK,False)
        for n in range(102):
            rid,*_ = self.s.claim(j)
            self.s.finish(rid,j,"ok",str(n))
        self.assertEqual(self.s.snapshot()["completed"],100)
        self.s.clear_runs()
        self.assertEqual(self.s.snapshot()["completed"],0)

    def test_failure_rescheduled(self):
        j = self.s.save(dict(TASK,kind="ollama",model="sample:local"),now=0)
        e = Engine(self.s)
        with patch("afterquota.model.answer",side_effect=ValueError("Model offline")):
            rid = e.dispatch(now=60)
            e.close()
        self.assertEqual(self.s.run(rid)["status"],"error")
        self.assertEqual(self.s.claim(now=120)[1],j)

    def test_feed_seen_after_success(self):
        spec = dict(TASK,kind="feed",prompt="green,blue",url="https://example.org/feed")
        j = self.s.save(spec)
        with patch("afterquota.sources.fetch",return_value={"a":"blue bird","b":"purple"}):
            rid,*_ = self.s.claim(j)
            txt,seen = execute(self.s,j,spec)
            self.assertEqual(seen,["a"])
            self.assertNotIn("purple",txt)
            self.s.finish(rid,j,"ok",txt,seen)
            self.assertFalse(execute(self.s,j,spec)[1])
            self.s.save(dict(spec,prompt="purple"),job=j)
            self.assertFalse(self.s.known(j))
