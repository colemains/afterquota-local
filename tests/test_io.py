import http.client
import json
import re
import socket
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler,HTTPServer
from unittest.mock import patch

from afterquota import model,sources
from afterquota.engine import Engine,execute
from afterquota.server import Dashboard,Service
from afterquota.store import Store


class Feed(unittest.TestCase):
    def test_variants(self):
        for xml in [b"<rss><channel><item><title>News</title><link>https://example.org/x</link></item></channel></rss>",
                    b'<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>News</title><link href="https://example.org/x"/></entry></feed>']:
            self.assertEqual(list(sources.parse_feed(xml).values()),["News\nhttps://example.org/x"])

    def test_bad_xml(self):
        for value in (b"<!DOCTYPE rss><rss/>",b"<!ENTITY bad>",b"<html/>",b"<rss>",b"<\x00r\x00s\x00s/>"):
            with self.assertRaises(ValueError):
                sources.parse_feed(value)

    def test_bad_links(self):
        for link in ("file:///tmp/x","http://example.org","https://user:pass@example.org",
                     "https://example.org:9999","https://example.org/\n","https://localhost"):
            with self.assertRaises(ValueError):
                sources.check_url(link)

    def test_private_addresses(self):
        for ip in ("127.0.0.1","10.1.2.3","169.254.169.254","192.168.0.1","100.64.0.2","224.0.0.1"):
            with patch.object(socket,"getaddrinfo",return_value=[(2,1,6,"",(ip,443))]),self.assertRaises(ValueError):
                sources.fetch("https://example.org/feed")


class FakeOllama(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    def send_json(self,obj):
        body=json.dumps(obj).encode()
        self.send_response(200)
        self.send_header("Content-Type","application/json")
        self.send_header("Content-Length",str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path=="/api/tags":
            self.send_json({"models":self.server.models})
        else:
            self.send_error(404)

    def do_POST(self):
        data=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.requests.append((self.path,data))
        if self.path=="/api/show":
            if data["model"]=="remote:latest":
                self.send_json({"remote_host":"example.com","details":{"format":"gguf"}})
            else:
                self.send_json({"details":{"format":"gguf"},"system":self.server.profiles.get(data["model"],"")})
        elif self.path=="/api/chat":
            self.send_json({"message":{"content":"Local fixture answer [1]"}})
        elif self.path=="/api/create":
            self.server.models.append({"name":data["model"]})
            self.server.profiles[data["model"]]=data["system"]
            self.send_json({"status":"success"})
        else:
            self.send_error(404)


class Integration(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store=Store(self.temp.name)
        self.engine=Engine(self.store)
        self.addCleanup(self.engine.close)
        self.service=Service(self.engine)

    def start(self,server):
        thread=threading.Thread(target=server.serve_forever,kwargs={"poll_interval":0.03})
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server


class ModelContract(Integration):
    def setUp(self):
        super().setUp()
        self.fake=self.start(HTTPServer(("127.0.0.1",0),FakeOllama))
        self.fake.models=[{"name":"test:4b"},{"name":"x:cloud"},{"name":"remote:latest"},{"name":"hosted:1","remote_host":"test"}]
        self.fake.requests=[]
        self.fake.profiles={}
        self.enterContext(patch.object(model,"PORT",self.fake.server_port))

    def test_chat_with_sources(self):
        self.store.set_profile("Be concise")
        self.service.request("note",{"title":"Volunteer","body":"The event is on Saturday."})
        answer=self.service.request("ask",{"prompt":"event","memory":True,"model":"test:4b"})
        self.assertIn("Saturday",answer["sources"][0])
        self.assertIn("fixture",answer["text"])
        route,data=self.fake.requests[-1]
        self.assertEqual(route,"/api/chat")
        self.assertFalse(data["stream"])
        self.assertIn("Be concise",data["messages"][0]["content"])
        self.assertIn("Saturday",data["messages"][-1]["content"])

    def test_no_unrequested_memory(self):
        self.service.request("note",{"title":"Secret","body":"Private"})
        self.service.request("ask",{"prompt":"Secret","memory":False,"model":"test:4b"})
        self.assertNotIn("Private",str(self.fake.requests))

    def test_no_cloud_or_remote(self):
        self.assertNotIn("x:cloud",model.installed())
        self.assertNotIn("hosted:1",model.installed())
        for name in ("missing:latest","remote","test:cloud","test:4b\nFROM foo","../x","https://example.com"):
            with self.assertRaises(ValueError):
                model.answer(name,"test","")
        self.assertFalse(any(p=="/api/chat" for p,_ in self.fake.requests))

    def test_create_and_no_overwrite(self):
        self.assertEqual(model.build("test:4b","mine","Speak plainly."),"mine:latest")
        data=next(j for p,j in self.fake.requests if p=="/api/create")
        self.assertEqual(data["from"],"test:4b")
        self.assertIn("Speak plainly.",data["system"])
        with self.assertRaises(ValueError):
            model.build("test:4b","mine","")

    def test_pinned_notes_after_build(self):
        self.service.request("note",{"title":"Project","body":"A blue compass"})
        doc=self.store.docs()[0]
        self.service.request("build",{"base":"test:4b","target":"mine","pins":[doc["id"]]})
        self.store.delete_doc(doc["id"])
        model.answer("mine","what was pinned?","")
        self.assertIn("blue compass",self.fake.requests[-1][1]["messages"][0]["content"])

    def test_recipe(self):
        result=model.recipe("test:4b","Keep it short.")
        self.assertTrue(result.startswith("FROM test:4b\n"))
        self.assertIn("Keep it short.",result)
        with self.assertRaises(ValueError):
            model.recipe("test:4b",'"""\nFROM other')

    def test_feed_model_job(self):
        spec={"kind":"ollama","tz":"UTC","prompt":"Summarize","url":"https://example.org/feed","model":"test:4b"}
        with patch("afterquota.sources.fetch",return_value={"one":"Headline"}):
            result,keys=execute(self.store,1,spec)
        self.assertEqual(keys,["one"])
        self.assertIn("Headline",result)
        self.assertIn("fixture",result)


class WebContract(Integration):
    def setUp(self):
        super().setUp()
        self.http=self.start(Dashboard(self.service,0))
        self.headers={"Origin":self.http.origin,"X-Local-Token":self.http.token,"Content-Type":"application/json"}

    def request(self,route="/",body=None,headers=None):
        conn=http.client.HTTPConnection("127.0.0.1",self.http.server_port,timeout=4)
        try:
            conn.request("GET" if body is None else "POST",route,body=body,headers=headers or {})
            response=conn.getresponse()
            return response.status,response.read()
        finally:
            conn.close()

    def test_foreign_origins(self):
        self.assertEqual(self.request("/",headers={"Host":"foreign.example"})[0],403)
        self.assertEqual(self.request("/",headers={"Sec-Fetch-Site":"cross-site"})[0],403)
        for headers in ({},{"Origin":self.http.origin},dict(self.headers,Origin="https://example.org")):
            self.assertEqual(self.request("/api/state",b"{}",headers)[0],403)
        self.assertEqual(self.request("/api/state",b"{}",self.headers)[0],200)

    def test_dashboard_assets(self):
        status,body=self.request()
        self.assertEqual(status,200)
        self.assertIn(self.http.token.encode(),body)
        js=self.request("/app.js")[1].decode()
        ids=re.findall(r' id="([^"]+)"',body.decode())
        self.assertEqual(len(ids),len(set(ids)))
        self.assertTrue(set(re.findall(r"\$\('([^']+)'\)",js))<=set(ids))
        for path in ("/mark.svg","/app.css"):
            self.assertEqual(self.request(path)[0],200)
        self.assertEqual(self.request("/../store.py")[0],404)
        self.assertNotIn("innerHTML",js)

    def test_dashboard_roundtrip(self):
        def call(route,p):
            status,data=self.request("/api/"+route,json.dumps(p).encode(),self.headers)
            self.assertEqual(status,200,data)
            return json.loads(data)
        _,body=self.request("/api/preview",b"Blue compass",dict(self.headers,**{"X-File":"journal.md"}))
        view=json.loads(body)
        self.assertEqual(call("restore",{"key":view["key"],"documents":[0]})["documents"],1)
        spec={"kind":"search","title":"Compass","prompt":"compass","mode":"interval","minutes":10}
        job=call("save",{"spec":spec,"enabled":True})["id"]
        run=call("action",{"id":job,"action":"run"})["id"]
        self.engine.pool.shutdown(wait=True)
        self.assertIn("Blue compass",call("result",{"id":run})["result"])
        self.assertEqual(call("state",{})["jobs"][0]["state"],"active")
        package=call("export",{"documents":True,"tasks":True})
        self.assertEqual(package["tasks"][0]["title"],"Compass")
        self.assertEqual(package["documents"][0]["body"],"Blue compass")

    def test_errors_return_json(self):
        for route,payload in [("action",b"{}"),("state",b"["),("save",b"[]"),("save",b"{}"),("read",b'{"id":true}')]:
            status,data=self.request("/api/"+route,payload,self.headers)
            self.assertEqual(status,400)
            self.assertTrue(json.loads(data)["error"])
