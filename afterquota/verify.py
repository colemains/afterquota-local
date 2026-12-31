"""Reproducible concurrency check with real timers and a disposable local database."""
import tempfile
import threading
import time

from .engine import Engine, ownership
from .store import Store


def verify(workers=8):
    """Hold each search at its return boundary so even very fast jobs overlap."""
    reached = threading.Event()
    observed = {}
    threads = set()
    guard = threading.Lock()

    def observe():
        # All workers are inside their search. No job has been allowed to finish.
        observed.update(store.health())
        reached.set()

    barrier = threading.Barrier(workers, action=observe, timeout=20)

    class CheckStore(Store):
        def search(self, query, limit=5):
            result = super().search(query, limit)
            with guard:
                threads.add(threading.get_ident())
            barrier.wait()
            return result

    with tempfile.TemporaryDirectory(prefix="afterquota-verify-") as home:
        store = CheckStore(home)
        store.restore({"documents":[dict(title="Sample", body=f"probe{i} found", origin="Note")
                                    for i in range(workers)]})
        due = int(time.time()) + 1
        jobs = store.add_tasks([dict(title=f"Search {i}", kind="search", prompt=f"probe{i}",
                                     mode="interval", minutes=5) for i in range(workers)], now=due-300)
        expected = {row["id"]: f"probe{i} found" for i, row in enumerate(jobs)}
        with ownership(store.home):
            engine = Engine(store, workers)
            try:
                engine.start()
                if not reached.wait(25):
                    raise ValueError("Concurrency check timed out. Check worker capacity and local storage.")
            finally:
                if not reached.is_set():
                    barrier.abort()
                engine.close()
        snap = store.snapshot()
        successful = {r["job"] for r in snap["runs"] if r["cause"] == "timer" and
                      r["scheduled"] == due and r["status"] == "ok" and expected[r["job"]] in r["preview"]}
        rearmed = {j["id"] for j in snap["jobs"] if j["state"] == "active" and j["due"] == due+300}
        if (len(threads) != workers or observed["running"] != workers or observed["active"] != workers
                or len(snap["runs"]) != workers or successful != expected.keys() or rearmed != successful):
            raise ValueError("Concurrency check failed. Expected one successful timer run per worker.")
        return {"result":"PASS", "workspace":"temporary", "active_timers":observed["active"],
                "overlapping_jobs":observed["running"], "worker_threads":len(threads),
                "verified_searches":len(successful), "next_runs_scheduled":len(rearmed),
                "method":"Local searches synchronized before returning. No AI model used."}
