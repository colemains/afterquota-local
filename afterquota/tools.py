"""Scheduling tools for commands and MCP clients. No network listener or model required."""
import json
import sqlite3
import sys
import time
from datetime import datetime
from pathlib import Path

from . import __version__
from .schedule import EVENTS, next_due, normalize, zone
from .engine import Engine

FIELDS = {
    "title": {"type":"string","maxLength":120},
    "kind": {"enum":["reminder","search","feed","ollama"],"type":"string"},
    "prompt": {"type":"string","maxLength":8000,"description":"Text, search terms, local prompt or comma-separated feed keywords."},
    "mode": {"enum":["once","interval","daily","weekly","monthly","event"],"type":"string"},
    "event": {"type":"string","enum":list(EVENTS),"description":"Local event only. No feeds."},
    "topic": {"type":"string","maxLength":64,"description":"Exact name for a local signal only."},
    "tz": {"type":"string","description":"IANA time zone. Defaults to UTC."},
    "minutes": {"type":"integer","minimum":1,"maximum":525600,"description":"Interval only."},
    "seconds": {"type":"integer","minimum":1,"maximum":31536000,
                "description":"Interval only. Supply minutes or seconds. Public feeds require at least 60 seconds."},
    "date": {"type":"string","description":"Once only, YYYY-MM-DD."},
    "time": {"type":"string","description":"24-hour HH:MM, required for calendar schedules."},
    "days": {"type":"array","items":{"type":"integer","minimum":0,"maximum":6},"description":"Weekly only, Monday 0 through Sunday 6."},
    "day": {"type":"integer","minimum":1,"maximum":31,"description":"Monthly day, clamped to the last day of shorter months."},
    "url": {"type":"string","description":"Public HTTPS RSS or Atom URL, required for feed. Optional for Ollama."},
    "model": {"type":"string","description":"Installed local Ollama model."},
    "memory": {"type":"boolean","description":"Include matching local notes in Ollama prompts."},
}
TASK = {"type":"object","properties":FIELDS,"required":["kind","mode","title"],"additionalProperties":False}
TOOLS = [
    {"name":"scheduler_status","description":"Return counts and recent polling status only.",
     "inputSchema":{"type":"object","properties":{},"additionalProperties":False},"annotations":{"readOnlyHint":True}},
    {"name":"preview_schedule","description":"Validate a task and show up to three projected local times without saving.",
     "inputSchema":TASK,"annotations":{"readOnlyHint":True}},
    {"name":"create_schedule","description":"Save a requested task locally. Timed reminders start enabled. All other actions require dashboard review and Resume. Exact replays keep the existing state. A separate scheduler must run.",
     "inputSchema":TASK,"annotations":{"destructiveHint":False,"idempotentHint":True,"openWorldHint":False}},
]
VERSIONS = ("2025-11-25","2025-06-18","2025-03-26","2024-11-05")


def validate(raw):
    if not isinstance(raw,dict) or raw.keys()-FIELDS.keys():
        raise ValueError("Use only the fields in the task schema.")
    if "memory" in raw and type(raw["memory"]) is not bool:
        raise ValueError("Memory must be true or false.")
    spec = normalize(raw)
    unused = raw.keys()-spec.keys()
    if spec["kind"]=="ollama" and raw.get("url")=="":
        unused.discard("url")
    if spec["mode"]=="interval" and "minutes" in spec:
        unused.discard("seconds")
    if unused:
        raise ValueError("Remove fields that do not apply to this action and frequency.")
    return spec


def preview(spec, now=None):
    if spec["mode"]=="event":
        return {"times":[],"tz":spec["tz"],"event":spec["event"],"topic":spec.get("topic")}
    after = int(time.time()) if now is None else now
    times = []
    for _ in range(3):
        after = next_due(spec,after)
        if after is None:
            break
        times.append(datetime.fromtimestamp(after,zone(spec["tz"])).isoformat())
    if not times:
        raise ValueError("Choose a future time.")
    return {"times":times,"tz":spec["tz"]}


def use(store, name, args, allow_run=()):
    if name=="run_schedule":
        if (not isinstance(args,dict) or set(args)!={"id"} or type(args["id"]) is not int
                or args["id"] not in allow_run):
            raise ValueError("Choose an explicitly allowed active task ID.")
        ticket = store.request_runs([args["id"]],active_only=True)[0]
        return dict(ticket,accepted=True,recent_heartbeat=store.health()["recent_heartbeat"])
    if name=="scheduler_status":
        if args!={}:
            raise ValueError("This tool has no parameters.")
        return store.health()
    spec = validate(args)
    if name=="preview_schedule":
        return preview(spec)
    if name!="create_schedule":
        raise ValueError("Unknown tool.")
    job = store.add_tasks([spec],enabled=spec["kind"]=="reminder" and spec["mode"]!="event")[0]
    return dict(job,recent_heartbeat=store.health()["recent_heartbeat"],
                review_required=job["state"]=="paused")


class Session:
    def __init__(self,store,allow_run=()):
        self.store = store
        self.phase = "new"
        self.allow_run = sorted(set(allow_run))
        self.tools = list(TOOLS)
        if self.allow_run:
            self.tools.append({
                "name":"run_schedule",
                "description":"Queue one extra run of an approved active local task. May contact its configured feed. Requires a running scheduler or tick. Leaves the timer unchanged.",
                "inputSchema":{"type":"object","properties":{"id":{"type":"integer","enum":self.allow_run}},
                               "required":["id"],"additionalProperties":False},
                "annotations":{"readOnlyHint":False,"idempotentHint":False,"openWorldHint":True}
            })

    def process(self,req):
        rid = req.get("id") if isinstance(req,dict) else None

        def failure(code,message):
            return {"jsonrpc":"2.0","id":rid,"error":{"code":code,"message":message}}

        if (not isinstance(req,dict) or req.get("jsonrpc")!="2.0"
                or not isinstance(req.get("method"),str) or ("id" in req and type(rid) not in (int,str))):
            return failure(-32600,"Invalid request")
        method,params = req["method"],req.get("params",{})
        if "id" not in req:
            if method=="notifications/initialized" and self.phase=="initializing":
                self.phase = "ready"
            return
        if not isinstance(params,dict):
            return failure(-32602,"Invalid parameters")
        if method=="ping":
            result = {}
        elif method=="initialize" and self.phase=="new":
            version = params.get("protocolVersion")
            if not isinstance(version,str):
                return failure(-32602,"A protocol version is required")
            self.phase = "initializing"
            result = {"protocolVersion":version if version in VERSIONS else VERSIONS[0],
                      "serverInfo":{"name":"afterquota-local","version":__version__},
                      "capabilities":{"tools":{"listChanged":False}}}
        elif self.phase!="ready":
            return failure(-32002,"Complete initialization first")
        elif method=="tools/list":
            result = {"tools":self.tools}
        elif method=="tools/call":
            if params.get("name") not in [t["name"] for t in self.tools]:
                return failure(-32602,"Unknown tool")
            try:
                data = use(self.store,params["name"],params.get("arguments",{}),self.allow_run)
                result = {"content":[{"type":"text","text":json.dumps(data)}],"isError":False}
            except (ValueError,TypeError,OverflowError) as e:
                result = {"content":[{"type":"text","text":str(e)[:240]}],"isError":True}
            except (sqlite3.Error,OSError):
                result = {"content":[{"type":"text","text":"Check local workspace access."}],"isError":True}
        else:
            return failure(-32601,"Method not found")
        return {"jsonrpc":"2.0","id":rid,"result":result}


def serve(store,allow_run=()):
    session = Session(store,allow_run)
    limit = 128 * 1024
    stream = sys.stdin.buffer
    while line := stream.readline(limit+1):
        try:
            if len(line)>limit:
                while line and not line.endswith(b"\n"):
                    line = stream.readline(limit)
                raise ValueError()
            response = session.process(json.loads(line.decode("utf-8")))
        except (ValueError,RecursionError):
            response = {"jsonrpc":"2.0","id":None,"error":{"code":-32700,"message":"Invalid JSON or line too large"}}
        if response is not None:
            print(json.dumps(response),flush=True)


def config(store,allow_run=()):
    script = Path(__file__).resolve().parents[1]/"scripts"/"local_tools.py"
    args = [str(script),"--home",str(store.home),"mcp"]
    for job in sorted(set(allow_run)):
        args.extend(["--allow-run",str(job)])
    return {"mcpServers":{"afterquota-local":{"command":sys.executable,"args":args}}}


def arguments(sub):
    mcp = sub.add_parser("mcp",help="Serve local scheduling tools via stdio")
    mcp.add_argument("--allow-run",action="append",type=int,default=[],metavar="ID",
                     help="Opt in to manual triggers for this active task ID. Repeat for more IDs.")
    mcp.add_argument(
        "--config",action="store_true",help="Print the local launch configuration and exit")
    sub.add_parser("tick",help="Process due timers once, without a dashboard")
    tasks = sub.add_parser("tasks",help="Manage schedules using JSON").add_subparsers(dest="op",required=True)
    for op in ("add","preview"):
        cmd = tasks.add_parser(op)
        cmd.add_argument("file",help="Task JSON, array of tasks, or - for stdin")
        if op=="add":
            cmd.add_argument("--paused",action="store_true")
    tasks.add_parser("list")
    tasks.add_parser("emit",help="Queue active tasks matching a named local signal").add_argument("topic")
    run = tasks.add_parser("run",help="Run task IDs now, or run every active task.")
    run.add_argument("ids",nargs="*",type=int,metavar="ID")
    run.add_argument("--all-active",action="store_true",help="Include every active task, including network feeds.")
    run.add_argument("--queue-only",action="store_true",help="Always leave execution to the scheduler or next tick.")
    tasks.add_parser("cancel",help="Cancel one waiting manual or event run").add_argument("id",type=int,help="Run ID")
    for op in ("pause","resume","delete","history","result"):
        tasks.add_parser(op).add_argument("id",type=int,help="Run ID" if op=="result" else "Task ID")


def tasks(store,args):
    if args.op=="emit":
        return store.emit(args.topic)
    if args.op=="run":
        if bool(args.ids)==args.all_active:
            raise ValueError("Supply task IDs or --all-active.")
        requests = store.request_runs(None if args.all_active else args.ids,active_only=args.all_active)
        if not args.queue_only:
            Engine(store,args.workers).run_requested(requests)
        return [dict(r,status=store.run(r["id"])["status"]) for r in requests]
    if args.op=="cancel":
        return store.cancel_request(args.id)
    if args.op=="list":
        return store.snapshot()["jobs"]
    if args.op in ("add","preview"):
        size = 16 * 1024 * 1024
        if args.file=="-":
            data = sys.stdin.buffer.read(size+1)
        else:
            with open(args.file,"rb") as f:
                data = f.read(size+1)
        if len(data)>size:
            raise ValueError("Split JSON into files up to 16 MiB.")
        raw = json.loads(data.decode("utf-8-sig"))
        specs = [validate(r) for r in (raw if isinstance(raw,list) else [raw])]
        if not specs:
            raise ValueError("Supply at least one task.")
        if args.op=="preview":
            return [preview(s) for s in specs]
        return store.add_tasks(specs,enabled=not args.paused)
    if args.op=="history":
        return store.history(args.id)
    if args.op=="result":
        return store.run(args.id)
    store.action(args.id,args.op)
    return {"id":args.id,"action":args.op}
