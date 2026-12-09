"""Exercise the real HTTP server with an isolated archive and Microsoft Edge."""
from contextlib import closing
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import time

from playwright.sync_api import sync_playwright
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from kaikou.scripts import learning_store as archive
from workbench.server import WorkbenchHTTPServer


def run():
    with TemporaryDirectory() as temp, sync_playwright() as pw:
        db=Path(temp)/"fixture.sqlite"
        archive.init(db)
        def save(kind,key,body,stage,**refs):
            with closing(archive.connect(db,writable=True)) as conn:
                archive.commit_event(conn,{"expected_revision":archive.get_status(conn)["revision"],
                    "event":{"kind":kind,"id":key,"lesson_id":"fixture","body":body},
                    "cursor":{"stage":stage,"lesson_id":"fixture",**refs}})
        nodes=[
            {"kind":"flashcard","prompt":"Recall","detail":"answer"},
            {"kind":"syntax_explorer","prompt":"Find the clause","detail":"A main clause"},
            {"kind":"error_repair","prompt":"Choose a verb","options":["is","are"],"correct":0},
            {"kind":"sentence_builder","prompt":"Build","options":["I","agree"]},
            {"kind":"semantic_contrast","prompt":"Which meaning?","options":["one","two"],"correct":1},
            {"kind":"active_recall","prompt":"Recall it"},
            {"kind":"passage_reader","prompt":"A full passage.","detail":"A complete note."},
            {"kind":"dashboard","prompt":"Evidence","detail":"No independent observation."}]
        save("interaction","review",{"stage":"REVIEW","nodes":nodes,"textFallback":"Complete text"},"REVIEW")
        with WorkbenchHTTPServer(db,0) as server:
            thread=Thread(target=server.serve_forever,daemon=True)
            thread.start()
            try:
                browser=pw.chromium.launch(channel="msedge",headless=True)
                page=browser.new_page(viewport={"width":390,"height":844},has_touch=True)
                errors=[]
                page.on("pageerror",lambda error: errors.append(str(error)))
                start=time.perf_counter()
                page.goto(server.origin)
                cards=page.locator("#activity article")
                cards.nth(7).wait_for()
                print(json.dumps({"browser":browser.version,"viewport":390,"navigationToActivitiesMs":(time.perf_counter()-start)*1000}))
                for index,component in enumerate(nodes):
                    card=cards.nth(index)
                    if "detail" in component:
                        card.get_by_role("button").first.click()
                        card.get_by_text(component["detail"],exact=True).wait_for()
                        page.wait_for_function("r => fetch('/api/overview').then(x=>x.json()).then(x=>x.revision>=r)",
                                               arg=archive_revision(db))
                        page.wait_for_timeout(60)
                    if component["kind"] in ("syntax_explorer","passage_reader","dashboard"):
                        continue
                    if card.locator("select").count():
                        card.locator("select").select_option(index=1)
                    elif component["kind"]=="sentence_builder":
                        for word in component["options"]:
                            card.get_by_role("button",name=word,exact=True).click()
                        assert card.locator("textarea").input_value()=="I agree"
                    else:
                        card.locator("textarea").fill("my answer")
                    card.get_by_role("button",name="提交本次回答").click()
                    card.get_by_text("已保存",exact=False).wait_for()
                save("question","q",{"prompt":"How would you choose?","target":"SECRET_TARGET"},"OUTPUT",question_id="q")
                page.set_viewport_size({"width":1280,"height":800})
                page.get_by_role("button",name="刷新记录").click()
                page.locator("#activity").get_by_text("How would you choose?").wait_for()
                assert "SECRET_TARGET" not in page.locator("#activity").inner_text()
                raw="  I 觉得 this works.\nAnother line."
                page.locator("#activity textarea").fill(raw)
                page.reload()
                page.locator("#activity textarea").wait_for()
                assert page.locator("#activity textarea").input_value()==raw
                page.locator("#activity").get_by_role("button",name="提交本次回答").click()
                page.locator("#activity").get_by_text("已保存",exact=False).wait_for()
                page.reload()
                page.get_by_text("原答已保存，等待聊天反馈").wait_for()
                with closing(archive.connect(db)) as conn:
                    cursor=archive.get_status(conn)["cursor"]
                    assert archive.verify_event_reference(conn,cursor["answer_id"],"answer","fixture")["answer"]==raw
                    counts=dict(conn.execute("select kind,count(*) from events group by kind"))
                    assert counts["hint"]==8 and counts["activity_attempt"]==5 and counts["answer"]==1
                assert not errors, errors
                print(json.dumps({"components":9,"counts":counts,"draftRestored":True,"reloadedFeedback":True,"pageErrors":errors}))
                browser.close()
            finally:
                server.shutdown()
                thread.join()


def archive_revision(db):
    with closing(archive.connect(db)) as conn:
        return archive.get_status(conn)["revision"]


if __name__=="__main__":
    run()

