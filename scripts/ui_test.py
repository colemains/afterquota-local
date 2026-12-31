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
        for key in ("inbox","memory","folders","models","chat","transfer","schedule"):
            tab(key)
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"),key
        get("new").click()
        get("title").fill("Check eight")
        get("prompt").fill("Task eight result.")
        get("mode").select_option("interval")
        get("minutes").fill("15")
        get("project").click()
        expect(get("projected")).to_contain_text(" · ")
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
        click("History · Check eight")
        expect(get("jobHistory")).to_contain_text("Task eight result.")
        page.keyboard.press("Escape")
        click("Pause · Check eight")
        expect(get("paused")).to_have_text("1")
        click("Resume · Check eight")
        expect(get("active")).to_have_text("8")
        click("Edit · Check eight")
        get("mode").select_option("weekly")
        click("Save task")
        expect(get("jobs")).to_contain_text("Mon, Tue")
        click("Duplicate · Check eight")
        expect(get("title")).to_have_value("Check eight · copy")
        get("mode").select_option("monthly")
        get("day").fill("31")
        get("project").click()
        expect(get("projected")).to_contain_text(" · ")
        page.keyboard.press("Escape")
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
        tab("folders")
        get("newFolder").click()
        get("folderName").fill("Studio")
        click("Save folder")
        expect(get("chatRows")).to_contain_text("Mine <script>")
        get("chatRows").locator("select").select_option(label="Studio")
        expect(get("chatRows")).to_contain_text("Confirmed example")
        get("autoFile").check()
        expect(get("autoFile")).to_be_checked()
        tab("chat")
        get("question").fill("The blue compass is in the studio.")
        get("askButton").click()
        expect(get("askButton")).to_be_enabled()
        get("saveChat").click()
        get("chatTitle").fill("Mine script · studio")
        get("storeChat").click()
        expect(get("saveChatDialog")).to_be_hidden()
        tab("folders")
        expect(get("chatRows")).to_contain_text("Auto-filed")
        expect(get("chatRows")).to_contain_text("Similar to")
        page.set_viewport_size({"width":390,"height":844})
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        click("Undo")
        expect(get("chatRows")).to_contain_text("Kept unfiled")
        click("Allow matching")
        expect(get("chatRows")).not_to_contain_text("Kept unfiled")
        get("organize").click()
        expect(get("scopeTitle")).to_have_text("Auto-filed")
        click("Confirm")
        expect(get("chatRows")).to_contain_text("No chats here")
        get("folderList").get_by_text("Studio",exact=True).click()
        expect(get("chatRows").locator(".chatRow")).to_have_count(2)
        assert not errors,errors
        browser.close()
        print("PASS · mobile and desktop, eighth task, history, edits, memory, search, transfer, recipe, folders, auto-file, corrections")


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
