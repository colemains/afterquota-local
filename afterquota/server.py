"""Private loopback dashboard and data-only import preview."""
import json
import secrets
import sqlite3
import threading
import time
import zipfile
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote
from zoneinfo import available_timezones
from . import folders, model, tools, transfer
from .schedule import string, normalize
from .engine import references

WEB = Path(__file__).with_name("web")
ASSETS = {"/":("index.html","text/html"),"/app.js":("app.js","text/javascript"),
          "/app.css":("app.css","text/css"),"/mark.svg":("mark.svg","image/svg+xml")}


def ident(value):
    if type(value) is not int or not 0 < value < 2**63:
        raise ValueError("Invalid identifier.")
    return value


class Service:
    def __init__(self,engine,demo=False):
        self.engine,self.store,self.demo = engine,engine.store,demo
        self.guard = threading.Lock()
        self.preview = None
        self.zones = sorted(available_timezones() | {"UTC"})

    def expire(self):
        with self.guard:
            if self.preview and self.preview[0]<time.monotonic():
                self.preview = None

    def stage(self,data,filename,replies):
        batch = transfer.parse(data,filename,replies)
        key = secrets.token_urlsafe(18)
        with self.guard:
            self.preview = (time.monotonic()+900,key,batch)
        return dict(key=key,documents=[dict(title=d["title"],origin=d["origin"],size=len(d["body"]),folder=d.get("folder"))
                                       for d in batch["documents"]],tasks=batch["tasks"],
                    profile=batch["profile"],skipped=batch["skipped"])

    def selected(self,p):
        self.expire()
        with self.guard:
            if not self.preview or self.preview[1]!=p.get("key"):
                raise ValueError("Preview expired or replaced. Select the file again.")
            return self.preview[2]

    def cancel(self,p):
        with self.guard:
            if self.preview and self.preview[1]==p.get("key"):
                self.preview = None

    def commit(self,p):
        batch = self.selected(p)
        changes = {"profile":batch["profile"]}
        for key in ("tasks","documents"):
            ids = p.get(key,[])
            if not isinstance(ids,list) or any(type(i)is not int or not 0<=i<len(batch[key]) for i in ids):
                raise ValueError("Invalid selection.")
            changes[key] = [batch[key][i] for i in dict.fromkeys(ids)]
        result = self.store.restore(changes,p.get("profile") is True,p.get("folders") is True)
        self.cancel(p)
        return result

    def request(self,route,p):
        db = self.store
        if route=="state":
            return dict(db.snapshot(),workers=self.engine.workers,beat=self.engine.beat,demo=self.demo,now=int(time.time()))
        if route=="zones":
            return self.zones
        if route=="schedule-preview":
            return tools.preview(normalize(p.get("spec")))
        if route=="history":
            return db.history(ident(p.get("id")))
        if route=="chats":
            with db.db() as conn:
                conn.execute("BEGIN")
                return folders.listing(conn,p.get("scope","all"),string(p.get("query",""),300,"Filter",True),p.get("page",0))
        if route=="save-chat":
            return db.restore({"documents":[transfer.document(p.get("title"),p.get("body"),"Local chat")]})
        if route in ("folder","remove-folder","move-chat","auto-file","organize","reconsider"):
            with db.db(True) as conn:
                if route=="folder":
                    fid = ident(p["id"]) if p.get("id") is not None else None
                    return {"id":folders.folder(conn,p.get("name"),fid)}
                if route=="remove-folder":
                    conn.execute("DELETE FROM folders WHERE id=?",(ident(p.get("id")),))
                elif route=="move-chat":
                    fid = ident(p["folder"]) if p.get("folder") is not None else None
                    folders.move(conn,ident(p.get("id")),fid)
                elif route=="reconsider":
                    conn.execute("DELETE FROM filing WHERE doc=? AND method='held'",(ident(p.get("id")),))
                elif route=="auto-file":
                    conn.execute("INSERT OR REPLACE INTO settings VALUES('auto_file',?)",
                                 ("1" if p.get("enabled") is True else "0",))
                elif route=="organize":
                    return folders.organize(conn)
                return {"ok":True}
        if route=="save":
            job = ident(p["id"]) if p.get("id") is not None else None
            return {"id":db.save(p.get("spec"),p.get("enabled") is True,job)}
        if route=="signal":
            tickets = db.emit(p.get("topic"))
            self.engine.wake.set()
            return tickets
        if route=="run-active":
            jobs = p.get("jobs")
            if not isinstance(jobs,list):
                raise ValueError("Select active tasks.")
            return self.engine.request(jobs,active_only=True)
        if route=="cancel-run":
            return db.cancel_request(ident(p.get("id")))
        if route=="action":
            job = ident(p.get("id"))
            if p.get("action")=="run":
                return self.engine.request([job])[0]
            db.action(job,p.get("action"))
        elif route=="result":
            return db.run(ident(p.get("id")))
        elif route=="clear":
            db.clear_runs()
        elif route=="docs":
            return db.docs(string(p.get("query",""),300,"Filter",True))
        elif route=="read":
            return db.read_doc(ident(p.get("id")))
        elif route=="forget":
            db.delete_doc(ident(p.get("id")))
        elif route=="note":
            return db.restore({"documents":[transfer.document(p.get("title"),p.get("body"),"Note")]})
        elif route=="profile":
            db.set_profile(p.get("profile"))
        elif route=="search":
            return {"sources":references(db,p.get("prompt"))}
        elif route=="models":
            return model.installed()
        elif route in ("recipe","build"):
            ids = p.get("pins",[])
            if not isinstance(ids,list) or len(ids)>20:
                raise ValueError("Choose at most 20 short notes.")
            docs = [db.read_doc(ident(i)) for i in ids]
            if route=="build":
                return {"model":model.build(p.get("base"),p.get("target"),db.profile(),docs)}
            return {"text":model.recipe(p.get("base"),db.profile(),docs)}
        elif route=="ask":
            refs = references(db,p.get("prompt")) if p.get("memory") is True else []
            return {"text":model.answer(p.get("model"),p.get("prompt"),db.profile(),refs,p.get("history",[])),
                    "sources":refs}
        elif route=="restore":
            return self.commit(p)
        elif route=="inspect":
            docs = self.selected(p)["documents"]
            index = p.get("index")
            if type(index) is not int or not 0<=index<len(docs):
                raise ValueError("Invalid preview index.")
            return docs[index]
        elif route=="cancel":
            self.cancel(p)
        else:
            raise ValueError("Unknown action.")
        return {"ok":True}


class Dashboard(ThreadingHTTPServer):
    daemon_threads = False
    allow_reuse_address = False

    def __init__(self,service,port):
        self.service = service
        self.token = secrets.token_hex(32)
        super().__init__(("127.0.0.1",port),Handler)
        self.host = f"127.0.0.1:{self.server_port}"
        self.origin = "http://"+self.host

    def service_actions(self):
        self.service.expire()


class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    def setup(self):
        super().setup()
        self.connection.settimeout(30)

    def reply(self,data,status=200,mime="application/json",download=False):
        if not isinstance(data,bytes):
            data = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type",mime+"; charset=utf-8")
        self.send_header("Content-Length",str(len(data)))
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("X-Frame-Options","DENY")
        self.send_header("Referrer-Policy","no-referrer")
        self.send_header("Cross-Origin-Resource-Policy","same-origin")
        self.send_header("Content-Security-Policy","default-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'; form-action 'none'")
        if download:
            self.send_header("Content-Disposition",'attachment; filename="workspace.aqlocal.json"')
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError,ConnectionResetError):
            pass

    def permitted(self):
        return self.headers.get_all("Host")==[self.server.host] and self.headers.get("Sec-Fetch-Site") in (None,"same-origin","none")

    def do_GET(self):
        if not self.permitted():
            return self.reply({"error":"Open the dashboard directly."},403)
        if self.path not in ASSETS:
            return self.reply({"error":"Unknown file."},404)
        name,mime = ASSETS[self.path]
        data = (WEB/name).read_bytes()
        self.reply(data.replace(b"__SESSION__",self.server.token.encode()) if self.path=="/" else data,mime=mime)

    def do_POST(self):
        if not self.permitted() or self.headers.get("Origin")!=self.server.origin or self.headers.get("X-Local-Token")!=self.server.token:
            return self.reply({"error":"Reload the local dashboard."},403)
        if not self.path.startswith("/api/"):
            return self.reply({"error":"Unknown route."},404)
        route,app = self.path[5:],self.server.service
        try:
            size = int(self.headers.get("Content-Length","-1"))
            if self.headers.get("Transfer-Encoding") or not 0<size<=(transfer.MAX_JSON if route=="preview" else 2**20):
                return self.reply({"error":"Invalid size. For large archives use the import command."},413)
            body = self.rfile.read(size)
            if len(body)!=size:
                raise ValueError("Incomplete upload.")
            if route=="preview":
                return self.reply(app.stage(body,unquote(self.headers.get("X-File","")),self.headers.get("X-Replies")=="yes"))
            if self.headers.get_content_type()!="application/json":
                return self.reply({"error":"Expected JSON."},415)
            p = json.loads(body)
            if not isinstance(p,dict):
                raise ValueError("Expected an object.")
            if route=="export":
                return self.reply(transfer.export(app.store,p.get("documents") is True,p.get("tasks") is True,
                                                   p.get("profile") is True,p.get("folders") is True),download=True)
            self.reply(app.request(route,p))
        except (UnicodeError,RecursionError,TypeError,AttributeError,KeyError,OverflowError,zipfile.BadZipFile,zlib.error,EOFError,IndexError):
            self.reply({"error":"Malformed data or unsupported export."},400)
        except ValueError as e:
            self.reply({"error":str(e)[:500]},400)
        except (sqlite3.Error,OSError):
            self.reply({"error":"Local storage or service error. Check permissions and free space."},500)
