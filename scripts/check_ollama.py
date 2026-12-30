"""Live acceptance test. No downloads, real personal data, model writes or subscriptions."""
import sys
import tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from afterquota import model
from afterquota.engine import Engine
from afterquota.store import Store


def main():
    name=model.require_local(sys.argv[1] if len(sys.argv)>1 else "qwen3:4b")
    with tempfile.TemporaryDirectory() as temp:
        store=Store(temp)
        store.restore({"documents":[{"title":"Atlas","origin":"Example",
                                     "body":"The Atlas sample reference number is AQ7829."}]})
        store.save({"title":"Model check","kind":"ollama","model":name,"memory":True,
                    "prompt":"Return only the Atlas sample reference number from the supplied note. /no_think",
                    "mode":"interval","minutes":1},now=0)
        e=Engine(store,1)
        try:
            rid=e.dispatch(now=60)
        finally:
            e.close()
        run=store.run(rid)
        answer=run["result"].split("── Reference material")[0].strip()
        if run["status"]!="ok":
            sys.exit("FAIL · "+answer)
        if "AQ7829" not in answer:
            sys.exit(f"Model ran but missed the test fact. Returned {answer!r}")
        print(f"PASS · {name} returned the test fact through a scheduled memory lookup.")


if __name__=="__main__":
    try:
        main()
    except ValueError as exc:
        sys.exit(str(exc))
