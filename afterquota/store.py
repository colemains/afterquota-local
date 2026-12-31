"""SQLite persistence. Claiming a run and advancing its timer are atomic."""
import hashlib
import json
import re
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

from . import folders
from .schedule import next_due, normalize, signal_name, string
from .transfer import document

SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS jobs(id INTEGER PRIMARY KEY AUTOINCREMENT,spec TEXT NOT NULL,due INTEGER,state TEXT);
CREATE INDEX IF NOT EXISTS due_jobs ON jobs(due);
CREATE INDEX IF NOT EXISTS task_definitions ON jobs(spec);
CREATE TABLE IF NOT EXISTS runs(
 id INTEGER PRIMARY KEY AUTOINCREMENT,job INTEGER REFERENCES jobs(id) ON DELETE CASCADE,
 title TEXT,kind TEXT,cause TEXT,scheduled INTEGER,started INTEGER,ended INTEGER,status TEXT,result TEXT DEFAULT '');
CREATE UNIQUE INDEX IF NOT EXISTS one_run ON runs(job) WHERE status='running';
CREATE INDEX IF NOT EXISTS history ON runs(job,id DESC);
CREATE UNIQUE INDEX IF NOT EXISTS queued_by_cause ON runs(job,cause) WHERE status='queued';
DROP INDEX IF EXISTS one_queued;
CREATE INDEX IF NOT EXISTS waiting_runs ON runs(scheduled,id) WHERE status='queued';
CREATE TABLE IF NOT EXISTS seen(job INTEGER REFERENCES jobs(id) ON DELETE CASCADE,item TEXT,PRIMARY KEY(job,item));
CREATE TABLE IF NOT EXISTS docs(id INTEGER PRIMARY KEY AUTOINCREMENT,fingerprint TEXT UNIQUE,title TEXT,body TEXT,origin TEXT);
CREATE VIRTUAL TABLE IF NOT EXISTS passages USING fts5(
 title,passage,doc UNINDEXED,part UNINDEXED,tokenize='unicode61 remove_diacritics 2');
"""


def canonical(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False)


class Store:
    def __init__(self, home):
        self.home = Path(home)
        self.home.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.path = self.home / "local.sqlite3"
        with self.db() as db:
            db.executescript(SCHEMA+folders.SCHEMA)

    @contextmanager
    def db(self, write=False):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys=ON")
            if write:
                db.execute("BEGIN IMMEDIATE")
            with db:
                yield db
        finally:
            db.close()

    def profile(self, db=None):
        if db is None:
            with self.db() as conn:
                return self.profile(conn)
        row = db.execute("SELECT value FROM settings WHERE key='profile'").fetchone()
        return row[0] if row else ""

    def set_profile(self, text):
        with self.db(True) as db:
            db.execute("INSERT OR REPLACE INTO settings VALUES('profile',?)",(string(text,4000,"Instructions",True),))

    def restore(self, batch, apply_profile=False, apply_folders=False):
        added = jobs = 0
        with self.db(True) as db:
            auto = folders.enabled(db)
            before = db.execute("SELECT coalesce(max(id),0) FROM docs").fetchone()[0]
            events = set()
            for raw in batch.get("documents", []):
                d = document(raw["title"], raw["body"], raw["origin"])
                fingerprint = hashlib.sha256(canonical(d).encode()).hexdigest()
                row = db.execute("INSERT OR IGNORE INTO docs(fingerprint,title,body,origin) VALUES(?,?,?,?)",
                                 (fingerprint,d["title"],d["body"],d["origin"]))
                if row.rowcount:
                    added += 1
                    events.add("document")
                    if d["origin"] == "Note":
                        events.add("note")
                    if d["origin"] in folders.ORIGINS:
                        events.add("chat")
                        if apply_folders and raw.get("folder"):
                            fid = folders.folder(db,raw["folder"],reuse=True)
                            db.execute("INSERT INTO filing(doc,folder,method) VALUES(?,?,'restored')",
                                       (row.lastrowid,fid))
                    db.executemany("INSERT INTO passages(title,passage,doc,part) VALUES(?,?,?,?)",
                                   ((d["title"],d["body"][i:i+1050],row.lastrowid,i//900+1)
                                    for i in range(0,len(d["body"]),900)))
            if "chat" in events and auto:
                folders.organize(db,before)
            for raw in batch.get("tasks", []):
                spec = canonical(normalize(raw))
                if not db.execute("SELECT 1 FROM jobs WHERE spec=?", (spec,)).fetchone():
                    db.execute("INSERT INTO jobs(spec,state) VALUES(?,'paused')", (spec,))
                    jobs += 1
            if apply_profile and batch.get("profile"):
                db.execute("INSERT OR REPLACE INTO settings VALUES('profile',?)",(string(batch["profile"],4000,"Profile"),))
            if events:
                self._trigger(db,events)
        return {"documents":added,"tasks":jobs}

    def docs(self, query=""):
        with self.db() as db:
            return [dict(r) for r in db.execute(
                "SELECT id,title,origin,length(body) size FROM docs WHERE instr(lower(title),lower(?)) ORDER BY id DESC LIMIT 200",
                (query,))]

    def read_doc(self, doc):
        with self.db() as db:
            r = db.execute("SELECT title,origin,body FROM docs WHERE id=?", (doc,)).fetchone()
            if not r:
                raise ValueError("Document not found.")
            return dict(r)

    def delete_doc(self, doc):
        with self.db(True) as db:
            db.execute("DELETE FROM passages WHERE doc=?", (doc,))
            db.execute("DELETE FROM docs WHERE id=?", (doc,))

    def search(self, query, limit=5):
        tokens = re.findall(r"[^\W_]+",string(query,8000,"Search").lower())
        skip = set("what where when how has have did does can my about is of and or in the for to a an are on please me do i this that".split())
        words = list(dict.fromkeys(t for t in tokens if t not in skip and len(t)<=100))[:24]
        if not words:
            return []
        expression = " OR ".join('"'+token+'"' for token in words)
        with self.db() as db:
            return [dict(r) for r in db.execute(
                """SELECT p.doc,p.part,p.title,p.passage,d.origin FROM passages p JOIN docs d ON p.doc=d.id
                   WHERE passages MATCH ? ORDER BY bm25(passages,1.8,1) LIMIT ?""",(expression,limit))]

    def save(self, raw, enabled=True, job=None, now=None):
        spec = normalize(raw)
        now = int(time.time()) if now is None else now
        due = next_due(spec,now) if enabled else None
        if enabled and due is None and spec["mode"]!="event":
            raise ValueError("Choose a future time.")
        values = (canonical(spec),due,"active" if enabled else "paused")
        with self.db(True) as db:
            if job is None:
                return db.execute("INSERT INTO jobs(spec,due,state) VALUES(?,?,?)",values).lastrowid
            old = self.idle(db,job)
            db.execute("UPDATE jobs SET spec=?,due=?,state=? WHERE id=?",(*values,job))
            if old["spec"] != values[0]:
                db.execute("DELETE FROM seen WHERE job=?",(job,))
            return job

    def add_tasks(self, raw, enabled=True, now=None):
        """Create a reviewed batch atomically. Replays preserve paused jobs and timers."""
        if not isinstance(raw, list) or not raw:
            raise ValueError("Supply a task or a nonempty list of tasks.")
        now = int(time.time()) if now is None else now
        results = []
        with self.db(True) as db:
            for item in raw:
                spec = normalize(item)
                key = canonical(spec)
                row = db.execute("SELECT id,state,due FROM jobs WHERE spec=? ORDER BY id LIMIT 1",(key,)).fetchone()
                if row:
                    results.append(dict(row,created=False))
                    continue
                due = next_due(spec,now) if enabled else None
                if enabled and due is None and spec["mode"]!="event":
                    raise ValueError("Choose a future time.")
                state = "active" if enabled else "paused"
                job = db.execute("INSERT INTO jobs(spec,due,state) VALUES(?,?,?)",(key,due,state)).lastrowid
                results.append(dict(id=job,state=state,due=due,created=True))
        return results

    def pulse(self, now):
        with self.db(True) as db:
            db.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('last_tick',?)",(str(now),))

    def health(self):
        now = int(time.time())
        with self.db() as db:
            db.execute("BEGIN")
            row = db.execute("SELECT value FROM settings WHERE key='last_tick'").fetchone()
            tick = int(row[0]) if row else 0
            counts = dict(db.execute("SELECT state,count(*) FROM jobs GROUP BY state"))
            due = db.execute("SELECT count(*) FROM jobs WHERE state='active' AND due<=?",(now,)).fetchone()[0]
            pending = db.execute("SELECT count(*) FROM runs WHERE status='queued'").fetchone()[0]
            running = db.execute("SELECT count(*) FROM runs WHERE status='running'").fetchone()[0]
            events = db.execute("SELECT count(*) FROM jobs WHERE state='active' AND due IS NULL").fetchone()[0]
            return dict(running=running,active_timers=counts.get("active",0)-events,active_events=events,
                        queued=pending,tasks=sum(counts.values()),active=counts.get("active",0),paused=counts.get("paused",0),
                        due=due,recent_heartbeat=bool(tick and 0<=now-tick<30),last_tick=tick or None)

    @staticmethod
    def _queue(db, job, spec, cause, now):
        queued = db.execute("SELECT id FROM runs WHERE job=? AND cause=? AND status='queued'",
                            (job,cause)).fetchone()
        if queued:
            return dict(job=job,id=queued[0],created=False)
        rid = db.execute("""INSERT INTO runs(job,title,kind,cause,scheduled,status)
                          VALUES(?,?,?,?,?,'queued')""",(job,spec["title"],spec["kind"],cause,now)).lastrowid
        return dict(job=job,id=rid,created=True)

    def _trigger(self, db, events, topic=None):
        # Runs and the change that triggered them commit together. Never copy
        # documents, input data or commands into an event.
        now = int(time.time())
        tickets = []
        for row in db.execute("SELECT id,spec FROM jobs WHERE state='active' AND due IS NULL ORDER BY id"):
            spec = json.loads(row["spec"])
            if spec["mode"]=="event" and spec["event"] in events and spec.get("topic")==topic:
                tickets.append(self._queue(db,row["id"],spec,"event",now))
        return tickets

    def emit(self, topic):
        name = signal_name(topic)
        with self.db(True) as db:
            return self._trigger(db,{"signal"},name)

    def request_runs(self, jobs, active_only=False, now=None):
        """Accept a batch atomically. One pending manual request per job survives restart."""
        now = int(time.time()) if now is None else now
        with self.db(True) as db:
            if jobs is None:
                jobs = [r[0] for r in db.execute("SELECT id FROM jobs WHERE state='active' ORDER BY id")]
            if not isinstance(jobs,list) or not jobs or any(type(j) is not int or not 0<j<2**63 for j in jobs):
                raise ValueError("Select at least one valid task.")
            requests = []
            for job in dict.fromkeys(jobs):
                row = db.execute("SELECT state,spec FROM jobs WHERE id=?",(job,)).fetchone()
                if not row or (active_only and row["state"]!="active"):
                    raise ValueError("A selected task is unavailable. Refresh the task list.")
                requests.append(self._queue(db,job,json.loads(row["spec"]),"manual",now))
            return requests

    def cancel_request(self, rid):
        with self.db(True) as db:
            changed = db.execute("""UPDATE runs SET status='cancelled',ended=?,result='Cancelled before starting.'
                                WHERE id=? AND status='queued'""",(int(time.time()),rid))
            if not changed.rowcount:
                raise ValueError("Request no longer waiting. Check its status in Inbox.")
            return {"id":rid,"status":"cancelled"}

    def history(self, job):
        with self.db() as db:
            if not db.execute("SELECT 1 FROM jobs WHERE id=?",(job,)).fetchone():
                raise ValueError("Task not found.")
            return [dict(r) for r in db.execute("""SELECT id,title,kind,status,cause,scheduled,started,ended,
                    substr(result,1,165) preview FROM runs WHERE job=? ORDER BY id DESC LIMIT 100""",(job,))]

    @staticmethod
    def idle(db, job):
        row = db.execute("SELECT * FROM jobs WHERE id=?",(job,)).fetchone()
        if row is None:
            raise ValueError("Task not found.")
        if db.execute("SELECT 1 FROM runs WHERE job=? AND status='running'",(job,)).fetchone():
            raise ValueError("Task is running. Wait for it to finish.")
        if db.execute("SELECT 1 FROM runs WHERE job=? AND status='queued'",(job,)).fetchone():
            raise ValueError("Cancel the waiting run first or wait for it to finish.")
        return row

    def action(self, job, action):
        with self.db(True) as db:
            if action=="pause":
                if not db.execute("UPDATE jobs SET state='paused',due=NULL WHERE id=?",(job,)).rowcount:
                    raise ValueError("Task not found.")
                db.execute("""UPDATE runs SET status='cancelled',ended=?,result='Cancelled when paused.'
                              WHERE job=? AND status='queued'""",(int(time.time()),job))
                return
            row = self.idle(db,job)
            if action == "delete":
                db.execute("DELETE FROM jobs WHERE id=?", (job,))
            elif action == "resume":
                if row["state"]=="active":
                    return
                spec = json.loads(row["spec"])
                due = next_due(spec,int(time.time()))
                if due is None and spec["mode"]!="event":
                    raise ValueError("Choose a future date before resuming.")
                db.execute("UPDATE jobs SET state='active',due=? WHERE id=?",(due,job))
            else:
                raise ValueError("Unknown task action.")

    def snapshot(self):
        with self.db() as db:
            db.execute("BEGIN")
            jobs = []
            for r in db.execute("""SELECT j.*,r.status last,r.ended,r.id last_id,
                q.id queued_id,e.id event_id,b.id running_id FROM jobs j
                LEFT JOIN runs q ON q.job=j.id AND q.status='queued' AND q.cause='manual'
                LEFT JOIN runs e ON e.job=j.id AND e.status='queued' AND e.cause='event'
                LEFT JOIN runs b ON b.job=j.id AND b.status='running'
                LEFT JOIN runs r ON r.id=(SELECT id FROM runs WHERE job=j.id ORDER BY id DESC LIMIT 1)
                ORDER BY j.due IS NULL,j.due,j.id"""):
                jobs.append(dict(dict(r),spec=json.loads(r["spec"])))
            runs = [dict(r) for r in db.execute("""SELECT id,job,title,kind,status,cause,scheduled,started,ended,
                        substr(result,1,165) preview FROM runs ORDER BY id DESC LIMIT 100""")]
            return dict(jobs=jobs,runs=runs,profile=self.profile(db),
                        documents=db.execute("SELECT count(*) FROM docs").fetchone()[0],
                        completed=db.execute("SELECT count(*) FROM runs WHERE status='ok'").fetchone()[0])

    def run(self, rid):
        with self.db() as db:
            row = db.execute("SELECT * FROM runs WHERE id=?",(rid,)).fetchone()
            if not row:
                raise ValueError("Run not found or expired.")
            return dict(row)

    def recover(self):
        with self.db(True) as db:
            db.execute("UPDATE runs SET status='interrupted',ended=?,result='Interrupted. Run again manually.' WHERE status='running'",
                       (int(time.time()),))

    @staticmethod
    def start_waiting(db, row, now):
        db.execute("UPDATE runs SET status='running',started=? WHERE id=?",(now,row["rid"]))
        return row["rid"],row["id"],json.loads(row["spec"])

    def claim_request(self,rid):
        """Single command-line run without starting a daemon or claiming unrelated timers."""
        with self.db(True) as db:
            row = db.execute("""SELECT j.id,j.spec,q.id rid FROM runs q JOIN jobs j ON j.id=q.job
                       WHERE q.id=? AND q.status='queued'
                       AND NOT EXISTS(SELECT 1 FROM runs WHERE job=j.id AND status='running')""",(rid,)).fetchone()
            if row:
                return self.start_waiting(db,row,int(time.time()))

    def claim(self, job=None, now=None, skip_model=False):
        wall = int(time.time())
        now = wall if now is None else now
        with self.db(True) as db:
            if job is None:
                # A manual request never consumes the timer. Serve the oldest eligible
                # work first, including an overdue timer on a manually requested job.
                rows = db.execute("""SELECT j.id,j.spec,j.due,q.id rid,q.scheduled ready,0 priority
                     FROM runs q JOIN jobs j ON j.id=q.job
                     WHERE q.status='queued' AND q.scheduled<=? AND
                     NOT EXISTS (SELECT 1 FROM runs WHERE job=j.id AND status='running')
                     UNION ALL SELECT j.id,j.spec,j.due,NULL,j.due,1 FROM jobs j
                     WHERE j.due<=? AND j.state='active' AND
                     NOT EXISTS (SELECT 1 FROM runs WHERE job=j.id AND status='running')
                     ORDER BY ready,priority,id,rid""",(now,now))
                row = next((r for r in rows if not skip_model or json.loads(r["spec"])["kind"]!="ollama"),None)
                if row is None:
                    return None
                if row["rid"] is not None:
                    return self.start_waiting(db,row,wall)
                spec = json.loads(row["spec"])
                due = next_due(spec,now,row["due"])
                db.execute("UPDATE jobs SET due=?,state=? WHERE id=?",(due,"active" if due else "finished",row["id"]))
                cause, scheduled = "timer", row["due"]
            else:
                row = self.idle(db,job)
                spec = json.loads(row["spec"])
                cause, scheduled = "manual", now
            rid = db.execute("""INSERT INTO runs(job,title,kind,cause,scheduled,started,status)
                VALUES(?,?,?,?,?,?,'running')""",(row["id"],spec["title"],spec["kind"],cause,scheduled,now)).lastrowid
            return rid,row["id"],spec

    def known(self, job):
        with self.db() as db:
            return {r[0] for r in db.execute("SELECT item FROM seen WHERE job=?",(job,))}

    def finish(self, rid, job, status, result, seen=()):
        with self.db(True) as db:
            db.execute("UPDATE runs SET status=?,result=?,ended=? WHERE id=? AND job=? AND status='running'",
                       (status,result[:60000],int(time.time()),rid,job))
            db.executemany("INSERT OR IGNORE INTO seen VALUES(?,?)",((job,item) for item in seen))
            db.execute("DELETE FROM seen WHERE job=? AND rowid NOT IN (SELECT rowid FROM seen WHERE job=? ORDER BY rowid DESC LIMIT 2000)",(job,job))
            db.execute("""DELETE FROM runs WHERE job=? AND status NOT IN ('queued','running')
                       AND id NOT IN (SELECT id FROM runs WHERE job=? AND status NOT IN ('queued','running')
                           ORDER BY id DESC LIMIT 100)""",(job,job))

    def clear_runs(self):
        with self.db(True) as db:
            db.execute("DELETE FROM runs WHERE status NOT IN ('running','queued')")
