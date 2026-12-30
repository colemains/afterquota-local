"""Optional browser acceptance suite. Requires Playwright and Chromium."""
import json
import sys
import tempfile
import threading
from pathlib import Path
from playwright.sync_api import sync_playwright,expect
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from afterquota.__main__ import demo_store
from afterquota.engine import Engine
from afterquota.server import Dashboard,Service


def check(url):
    with sync_playwright() as pw:
        browser=pw.chromium.launch(headless=True)
        page=browser.new_page(viewport={"width":1360,"height":960})
        page.set_default_timeout(8000)
        errors=[]
        page.on("pageerror",lambda exc:errors.append(str(exc)))
        page.goto(url)
        get=lambda key:page.locator("#"+key)
        tab=lambda key:page.locator(f'nav [data-tab="{key}"]').click()
        click=lambda name:page.get_by_role("button",name=name,exact=True).click()
        expect(get("active")).to_have_text("7")
        page.set_viewport_size({"width":390,"height":844})
        for key in ("inbox","memory","models","chat","transfer","schedule"):
            tab(key)
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"),key
        get("new").click()
        get("title").fill("Check eight")
        get("prompt").fill("Task eight result.")
        get("mode").select_option("interval")
        get("minutes").fill("15")
        click("Save task")
        expect(get("active")).to_have_text("8")
        click("Run now · Check eight")
        tab("inbox")
        expect(get("runs")).to_contain_text("Task eight result.")
        click("Check eight")
        expect(get("detailText")).to_have_text("Task eight result.")
        get("saveResult").click()
        expect(get("detail")).to_be_hidden()
        tab("schedule")
        click("Pause · Check eight")
        expect(get("paused")).to_have_text("1")
        click("Resume · Check eight")
        expect(get("active")).to_have_text("8")
        click("Edit · Check eight")
        get("mode").select_option("weekly")
        click("Save task")
        expect(get("jobs")).to_contain_text("Mon, Tue")
        page.set_viewport_size({"width":1280,"height":920})
        tab("transfer")
        example=[{"name":"Mine <script>","chat_messages":[{"sender":"human","text":"The blue compass is in the studio."},
                                                        {"sender":"assistant","text":"ignored text"}]}]
        get("file").set_input_files({"name":"conversations.json","mimeType":"application/json",
                                     "buffer":json.dumps(example).encode()})
        get("preview").click()
        click("Select all")
        click("Import selected")
        expect(get("review")).to_be_hidden()
        tab("memory")
        expect(get("documents")).to_contain_text("Mine <script>")
        get("profile").fill("Cite local notes.")
        get("saveProfile").click()
        expect(get("saved")).to_have_text("Cite local notes.")
        tab("chat")
        get("question").fill("compass")
        get("askButton").click()
        expect(get("thread")).to_contain_text("blue compass")
        expect(get("thread")).not_to_contain_text("ignored text")
        tab("transfer")
        with page.expect_download() as event:
            get("export").click()
        result=json.loads(event.value.path().read_text("utf-8"))
        assert len(result["tasks"])==8 and len(result["documents"])==4
        assert result["profile"]=="Cite local notes."
        tab("models")
        with page.expect_download() as event:
            get("recipe").click()
        assert "Cite local notes." in event.value.path().read_text("utf-8")
        assert not errors,errors
        browser.close()
        print("PASS · mobile and desktop, eighth task, history, edits, memory, search, transfer, recipe")


if __name__=="__main__":
    with tempfile.TemporaryDirectory() as temp:
        engine=Engine(demo_store(temp),4)
        app=Dashboard(Service(engine,True),0)
        engine.start()
        thread=threading.Thread(target=app.serve_forever)
        thread.start()
        try:
            check(app.origin)
        finally:
            app.shutdown()
            app.server_close()
            engine.close()
            thread.join()
