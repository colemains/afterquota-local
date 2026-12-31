import json
import tempfile
import unittest
from pathlib import Path

from afterquota import transfer
from afterquota.engine import Engine
from afterquota.server import Service
from afterquota.store import Store


class Filing(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(tmp.name)
        self.engine = Engine(self.store)
        self.addCleanup(self.engine.close)
        self.api = Service(self.engine)
        self.request = self.api.request

    def add(self,title,body,source="ChatGPT"):
        self.store.restore({"documents":[transfer.document(title,body,source)]})
        return self.store.docs(title)[0]["id"]

    def seed(self):
        fid = self.request("folder",dict(name="Space"))["id"]
        doc = self.add("Saturn telescope alignment","You · Adjust telescope focus for Saturn observation.")
        self.request("move-chat",dict(id=doc,folder=fid))
        return fid,doc

    def test_matching_and_confirming(self):
        fid,doc = self.seed()
        self.add("Saturn telescope focus","You · Telescope focus for Saturn","Claude")
        self.add("Tea","You · Compare green tea and ginger.")
        self.add("Telescope only","You · Telescope.")
        self.add("Saturn telescope alignment","Read about Saturn telescope.","File")
        self.assertEqual(self.request("chats",{})["automatic"],0)
        self.assertEqual(self.request("organize",{}),dict(scanned=3,filed=1,examples=1))
        match = self.request("chats",{"scope":"automatic"})["chats"][0]
        self.assertEqual(match["folder"],fid)
        self.assertEqual(match["example"],"Saturn telescope alignment")
        self.assertEqual(self.request("organize",{})["examples"],1)
        self.request("move-chat",dict(id=match["id"],folder=fid))
        self.assertEqual(self.request("organize",{})["examples"],2)
        self.assertEqual(self.request("chats",{})["automatic"],0)
        self.assertEqual(self.request("chats",{})["unfiled"],2)
        self.assertEqual(self.request("chats",{})["total"],4)

    def test_ambiguous_and_generic_matches_abstain(self):
        self.seed()
        other = self.request("folder",dict(name="Optics"))["id"]
        doc = self.add("Saturn telescope alignment","You · Adjust telescope focus for Saturn observation.","Claude")
        self.request("move-chat",dict(id=doc,folder=other))
        self.add("Saturn telescope focus","You · Adjust telescope focus for Saturn")
        self.add("Untitled chat","You · Help me with this.\n\nAssistant · Saturn telescope alignment")
        self.assertEqual(self.request("organize",{})["filed"],0)

    def test_automatic_import_persists_without_retraining(self):
        fid,_ = self.seed()
        self.request("auto-file",{"enabled":True})
        data = [{"name":"Saturn telescope","chat_messages":[{"sender":"human","text":"Adjust Saturn telescope focus."}]}]
        staged = self.api.stage(json.dumps(data).encode(),"conversations.json",False)
        self.assertEqual(self.request("chats",{})["automatic"],0)
        self.api.commit(dict(key=staged["key"],documents=[0]))
        engine = Engine(Store(self.store.home))
        self.addCleanup(engine.close)
        listing = Service(engine).request("chats",{"scope":fid})
        self.assertTrue(listing["enabled"])
        self.assertEqual(listing["automatic"],1)
        self.assertEqual(listing["folders"][0]["examples"],1)
        self.request("auto-file",{"enabled":False})
        self.request("save-chat",dict(title="Saturn telescope focus",body="Saturn telescope focus again"))
        self.assertEqual(self.request("chats",{})["unfiled"],1)

    def test_undo_manual_correction_and_safe_deletion(self):
        fid,doc = self.seed()
        self.request("auto-file",{"enabled":True})
        new = self.add("Saturn telescope focus","You · Adjust Saturn telescope focus")
        self.request("move-chat",{"id":new,"folder":None})
        self.assertEqual(self.request("organize",{})["filed"],0)
        self.request("reconsider",{"id":new})
        self.assertEqual(self.request("organize",{})["filed"],1)
        self.store.delete_doc(doc)
        self.assertIsNone(self.request("chats",{})["chats"][0]["example"])
        self.request("folder",dict(name="Astronomy",id=fid))
        self.assertEqual(self.request("chats",{})["folders"][0]["name"],"Astronomy")
        self.request("remove-folder",dict(id=fid))
        self.assertEqual(self.request("chats",{})["unfiled"],1)
        self.assertEqual(self.store.read_doc(new)["title"],"Saturn telescope focus")
        self.assertTrue(self.store.search("Saturn"))

    def test_folder_labels_are_optional_and_never_automatic_examples(self):
        self.seed()
        raw = transfer.export(self.store)
        self.assertNotIn(b'"folder"',transfer.export(self.store,include_folders=False))
        restored = Store(self.store.home/"target")
        engine = Engine(restored)
        self.addCleanup(engine.close)
        svc = Service(engine)
        staged = svc.stage(raw,"workspace.json",False)
        self.assertEqual(staged["documents"][0]["folder"],"Space")
        svc.commit(dict(key=staged["key"],documents=[0],folders=True))
        result = svc.request("chats",{})
        self.assertEqual(result["folders"][0]["examples"],0)
        self.assertEqual(result["chats"][0]["method"],"restored")
        self.assertFalse(result["enabled"])
        self.assertEqual(raw,transfer.export(restored))
        other = Store(self.store.home/"without")
        other.restore(transfer.parse(raw,"test.json"))
        with other.db() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM folders").fetchone()[0],0)

    def test_pagination_filters_invalid_inputs_and_no_silent_overwrite(self):
        self.store.restore({"documents":[transfer.document(f"Thread {i}","example","Conversation") for i in range(115)]})
        self.assertEqual(len(self.request("chats",{"page":2})["chats"]),15)
        self.assertEqual(self.request("chats",{"query":"Thread 11"})["count"],6)
        fid,_ = self.seed()
        note = self.add("A note","Example","Note")
        for route,args in [("folder",dict(name="space ")),("folder",dict(name="x\ny")),
                          ("move-chat",dict(id=note,folder=fid)),("chats",{"scope":"bad"}),
                          ("chats",{"page":True}),("remove-folder",{"id":False})]:
            with self.assertRaises(ValueError):
                self.request(route,args)
