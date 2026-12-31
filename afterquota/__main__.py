import argparse
import json
import os
import signal
import sqlite3
import sys
import tempfile
import threading
import time
import webbrowser
import zipfile
from pathlib import Path

from . import __version__, model, transfer, tools
from .engine import Engine, ownership, references
from .server import Dashboard, Service
from .store import Store


def demo_store(home):
    store = Store(home)
    store.restore({"documents":[
        transfer.document("Field guide · Atlas","Atlas release checklist: verify offline startup and ask two volunteers to test restore.","Note"),
        transfer.document("Studio notebook","Next recording session: bring the spare microphone and check chapter markers.","Note")]})
    for title,kind,prompt,minutes in [
        ("Review release checklist","search","Atlas checklist",30),
        ("Morning planning","reminder","Choose a single priority.",60),
        ("Prepare studio notes","search","recording session",90),
        ("Back up the workspace","reminder","Check that the backup opens.",180),
        ("Weekly retrospective","reminder","Record one lesson and one decision.",10080),
        ("Find volunteer notes","search","volunteers",360),
        ("Stretch break","reminder","Step away for five minutes.",45)]:
        store.save(dict(title=title,kind=kind,prompt=prompt,mode="interval",minutes=minutes),now=int(time.time())-minutes*60)
    return store


def serve(store,args):
    with ownership(store.home):
        engine = Engine(store,args.workers)
        server = Dashboard(Service(engine,args.demo),args.port)
        try:
            engine.start()
            print(f"AfterQuota Local {__version__}  {server.origin}/\nData: {store.home}\nWorkers: {args.workers} (one local model at a time)\nKeep this process running. Ctrl+C stops it.",flush=True)
            if not args.no_open:
                threading.Timer(0.5,webbrowser.open,args=(server.origin+"/",)).start()
            signal.signal(signal.SIGTERM,signal.default_int_handler)
            server.serve_forever(poll_interval=0.4)
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()
            engine.close()


def main():
    parser = argparse.ArgumentParser(prog="python -m afterquota",description="Local scheduling, memory and model profiles")
    parser.add_argument("--home",type=Path,default=Path.home()/".afterquota-local")
    parser.add_argument("--port",type=int,default=8765)
    parser.add_argument("--workers",type=int,choices=range(1,17),help="Parallel jobs (default 2, or 8 for verify)")
    parser.add_argument("--no-open",action="store_true")
    parser.add_argument("--demo",action="store_true",help="Start a temporary example workspace")
    parser.add_argument("--version",action="version",version=__version__)
    sub = parser.add_subparsers(dest="cmd")
    imp = sub.add_parser("import",help="Inspect a local export. Use --save to add all supported entries.")
    imp.add_argument("file",type=Path)
    for flag in ("--save","--replies","--apply-profile","--apply-folders"):
        imp.add_argument(flag,action="store_true")
    sub.add_parser("export").add_argument("file",type=Path)
    comp = sub.add_parser("compile",help="Write an Ollama Modelfile from a reviewed package")
    comp.add_argument("file",type=Path)
    comp.add_argument("output",type=Path)
    comp.add_argument("--base",default="qwen3:4b")
    comp.add_argument("--include-documents",action="store_true")
    ask = sub.add_parser("ask")
    ask.add_argument("prompt")
    ask.add_argument("--model")
    sub.add_parser("verify",help="Check overlapping scheduled searches in a temporary workspace")
    sub.add_parser("status")
    sub.add_parser("models")
    tools.arguments(sub)
    args = parser.parse_args()
    args.workers = args.workers or (8 if args.cmd=="verify" else 2)
    if not 0<=args.port<=65535:
        parser.error("Invalid port.")
    if os.name!="nt":
        os.umask(0o077)
    if args.demo:
        if args.cmd:
            parser.error("Run --demo without a subcommand.")
        with tempfile.TemporaryDirectory(prefix="afterquota-demo-") as temp:
            return serve(demo_store(temp),args)
    if args.cmd=="verify":
        from .verify import verify
        print(json.dumps(verify(args.workers),indent=2))
        return
    if args.cmd=="compile":
        if args.file.stat().st_size>transfer.MAX_JSON:
            raise ValueError("Choose a smaller package.")
        raw = args.file.read_bytes()
        obj = json.loads(raw)
        if not isinstance(obj,dict) or obj.get("format")!=transfer.FORMAT:
            raise ValueError("Review and export a workspace package before compiling.")
        batch = transfer.parse(raw,args.file.name)
        docs = batch["documents"] if args.include_documents else []
        recipe = model.recipe(args.base,batch["profile"],docs)
        with args.output.open("x",encoding="utf-8",newline="") as f:
            f.write(recipe)
        print(f"Created a private Modelfile with {len(docs)} pinned documents. Base weights are separate.")
        return
    store = Store(args.home.expanduser().resolve())
    if args.cmd=="mcp":
        if args.allow_run:
            available = {job["id"] for job in store.snapshot()["jobs"]}
            if not set(args.allow_run)<=available:
                raise ValueError("Review --allow-run IDs against tasks list for this workspace.")
        if args.config:
            print(json.dumps(tools.config(store,args.allow_run),indent=2))
        else:
            tools.serve(store,args.allow_run)
    elif args.cmd=="tick":
        print(json.dumps({"run_ids":Engine(store,args.workers).tick()}))
    elif args.cmd=="tasks":
        print(json.dumps(tools.tasks(store,args)))
    elif args.cmd=="import":
        b = transfer.parse(args.file,args.file.name,args.replies)
        print(f"Found {len(b['documents'])} documents, {len(b['tasks'])} schedules, profile: {bool(b['profile'])}, skipped chats: {b['skipped']}.")
        if args.save:
            print("Added (tasks paused):",store.restore(b,args.apply_profile,args.apply_folders))
        else:
            print("Preview only. Use the dashboard for selection or --save for all entries.")
    elif args.cmd=="export":
        if args.file.suffix.lower()!=".json":
            raise ValueError("Use a private .aqlocal.json filename.")
        data = transfer.export(store)
        with args.file.open("xb") as f:
            f.write(data)
        print("Saved a plaintext package. Keep it private.")
    elif args.cmd=="ask":
        refs = references(store,args.prompt)
        if args.model:
            print(model.answer(args.model,args.prompt,store.profile(),refs))
        print("\n\n".join(refs) or "No local matches.")
    elif args.cmd=="status":
        s = store.snapshot()
        print(json.dumps(dict(store.health(),
                              documents=s["documents"],successful_runs_retained=s["completed"])))
    elif args.cmd=="models":
        print("\n".join(model.installed()) or "No local models detected.")
    else:
        serve(store,args)


if __name__=="__main__":
    try:
        main()
    except (ValueError,OSError,sqlite3.Error,zipfile.BadZipFile,RecursionError,TypeError,OverflowError) as exc:
        sys.exit(f"AfterQuota Local: {exc}")
