import logging
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime
from . import model, sources
from .schedule import zone


class WorkspaceBusy(ValueError):
    pass


@contextmanager
def ownership(home):
    with (home/"scheduler.lock").open("a+b") as stream:
        try:
            if os.name=="nt":
                import msvcrt
                if not stream.tell():
                    stream.write(b"0")
                    stream.flush()
                stream.seek(0)
                msvcrt.locking(stream.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(stream,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError:
            raise WorkspaceBusy("Cannot lock workspace. Another scheduler may be running.") from None
        yield


def references(store,query):
    return [f"[{n}] {x['title']} · {x['origin']} · passage {x['part']}\n{x['passage']}"
            for n,x in enumerate(store.search(query),1)]


def execute(store,job,spec):
    kind,prompt = spec["kind"],spec["prompt"]
    if kind=="reminder":
        return prompt,()
    if kind=="search":
        return "\n\n".join(references(store,prompt)) or "No matching passages.",()
    refs,keys = [],[]
    if spec.get("url"):
        known = store.known(job)
        terms = [s.strip().casefold() for s in prompt.split(",") if s.strip()] if kind=="feed" else []
        for key,entry in sources.fetch(spec["url"]).items():
            if key in known or (terms and not any(t in entry.casefold() for t in terms)):
                continue
            keys.append(key)
            refs.append(f"[F{len(keys)}] {entry[:1200]}")
            if len(keys)==(4 if kind=="ollama" else 20):
                break
        if not refs:
            return "No new matching feed entries.",()
        if kind=="feed":
            return "\n\n".join(refs),keys
    if spec.get("memory"):
        refs.extend(references(store,prompt))
    when = datetime.now(zone(spec["tz"])).isoformat(timespec="minutes")
    answer = model.answer(spec["model"],prompt,store.profile(),["Local time "+when]+refs)
    if refs:
        answer += "\n\n── Reference material ──\n"+"\n\n".join(refs)
    return answer,keys


class Engine:
    def __init__(self,store,workers=2):
        self.store,self.workers = store,workers
        self.pool = ThreadPoolExecutor(max_workers=workers)
        self.pending = {}
        self.gate = threading.Lock()
        self.stop = threading.Event()
        self.wake = threading.Event()
        self.thread = threading.Thread(target=self.loop,daemon=True)
        self.beat = 0

    def start(self):
        self.store.recover()
        self.thread.start()

    def close(self):
        self.stop.set()
        self.wake.set()
        if self.thread.is_alive():
            self.thread.join()
            self.store.pulse(0)
        self.pool.shutdown(wait=True)

    def run_one(self,ticket):
        rid,job,spec = ticket
        try:
            result,seen = execute(self.store,job,spec)
            status = "quiet" if spec.get("url") and not seen else "ok"
        except ValueError as e:
            result,seen,status = str(e)[:600],(),"error"
        except Exception as e:
            result,seen,status = f"{type(e).__name__}. Check the local model or feed availability.",(),"error"
        self.store.finish(rid,job,status,result,seen)

    def request(self,jobs,active_only=False):
        if self.stop.is_set():
            raise ValueError("Shutting down.")
        requests = self.store.request_runs(jobs,active_only)
        self.wake.set()
        # Start immediately when there is capacity, even without a polling thread.
        self.dispatch()
        return requests

    def run_requested(self,requests):
        """A second process only queues work. An idle workspace can run it inline."""
        try:
            with ownership(self.store.home):
                self.store.recover()
                def run_selected(request):
                    # Claim inside the worker so other requests remain cancellable.
                    ticket = self.store.claim_request(request["id"])
                    if ticket:
                        self.run_one(ticket)
                futures = [self.pool.submit(run_selected, request) for request in requests]
                # Keep ownership until all workers finish, even if a write fails.
                self.pool.shutdown(wait=True)
                for future in futures:
                    future.result()
        except WorkspaceBusy:
            pass
        finally:
            self.close()

    def dispatch(self,job=None,now=None):
        with self.gate:
            if self.stop.is_set():
                raise ValueError("Shutting down.")
            for future in list(self.pending):
                if future.done():
                    del self.pending[future]
                    if future.exception():
                        logging.error("Could not record run. Check the database and free space.")
            if len(self.pending)>=self.workers:
                if job is not None:
                    raise ValueError("Workers busy. Retry shortly.")
                return
            ticket = self.store.claim(job,now,skip_model="ollama" in self.pending.values())
            if ticket:
                work = self.pool.submit(self.run_one,ticket)
                self.pending[work] = ticket[2]["kind"]
                work.add_done_callback(lambda _: self.wake.set())
                return ticket[0]

    def tick(self):
        """Drain one snapshot of due timers while holding the workspace lock."""
        with ownership(self.store.home):
            self.store.recover()
            cutoff = int(time.time())
            run_ids = []
            try:
                while True:
                    self.wake.clear()
                    rid = self.dispatch(now=cutoff)
                    if rid:
                        run_ids.append(rid)
                    elif self.pending:
                        self.wake.wait(0.5)
                    else:
                        break
                self.store.pulse(int(time.time()))
                return run_ids
            finally:
                self.close()

    def loop(self):
        pulse = 0
        while not self.stop.is_set():
            self.wake.clear()
            try:
                for _ in range(self.workers):
                    if not self.dispatch():
                        break
                self.beat = int(time.time())
                if not 0 <= self.beat - pulse < 10:
                    self.store.pulse(self.beat)
                    pulse = self.beat
            except Exception as exc:
                logging.error("Tick failed (%s). Retrying.",type(exc).__name__)
            self.wake.wait(0.5)
