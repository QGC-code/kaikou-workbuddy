"""Edge MCP Apps bridge harness with explicit host denial and retry. No real learner."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from contextlib import closing
from playwright.sync_api import sync_playwright

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from workbench.mcp_app import resource, dispatch
from kaikou.scripts import learning_store as archive

with TemporaryDirectory() as temp,sync_playwright() as pw:
    db=Path(temp)/"fixture.sqlite"
    archive.init(db)
    with closing(archive.connect(db,writable=True)) as conn:
        archive.commit_event(conn,{"expected_revision":0,"event":{"id":"q","kind":"question","lesson_id":"demo",
            "body":{"prompt":"How would you decide?"}},"cursor":{"stage":"OUTPUT","lesson_id":"demo","question_id":"q"}})
    browser=pw.chromium.launch(channel="msedge",headless=True)
    page=browser.new_page()
    calls=[]
    def handle(message):
        calls.append(message["method"])
        if message["method"]=="ui/initialize":
            return {"protocolVersion":"2026-01-26","hostInfo":{"name":"test","version":"1"},"hostCapabilities":{}}
        return dispatch(db,message["method"],message.get("params",{}))
    page.expose_function("dispatchFixture",handle)
    page.route("http://127.0.0.1/fixture",lambda route:route.fulfill(content_type="text/html",body="<html></html>"))
    page.goto("http://127.0.0.1/fixture")
    page.set_content("""<script>
    let deny=true;
    addEventListener("message",async event=>{
      const req=event.data;
      if(!req.id)return;
      if(req.params?.name==="submit_activity" && deny) {
        deny=false;event.source.postMessage({jsonrpc:"2.0",id:req.id,error:{code:-32000,message:"授权拒绝"}},"*");
      } else {
        const result=await window.dispatchFixture(req);
        event.source.postMessage({jsonrpc:"2.0",id:req.id,result},"*");
      }
    });
    </script><iframe id="app"></iframe>""")
    page.locator("#app").evaluate("(el,html)=>{el.srcdoc=html;}",resource())
    app=page.frame_locator("#app")
    app.locator("textarea").fill("My original 原答.")
    app.get_by_role("button",name="提交本次回答").click()
    app.get_by_text("授权拒绝",exact=False).wait_for()
    with closing(archive.connect(db)) as conn:
        assert archive.get_status(conn)["revision"]==1
    app.get_by_role("button",name="提交本次回答").click()
    app.get_by_text("已保存",exact=False).wait_for()
    with closing(archive.connect(db)) as conn:
        assert archive.get_status(conn)["revision"]==2
    print(json.dumps({"host":"Edge simulated MCP Apps parent","calls":calls,"deniedPreserved":True,"retryConfirmed":True}))
    browser.close()

