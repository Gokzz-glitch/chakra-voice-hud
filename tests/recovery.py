"""Browser-recognition adapter fault injection. No physical device is involved."""
import json
from pathlib import Path
from playwright.sync_api import sync_playwright, expect
out=Path("evidence")
out.mkdir(exist_ok=True)
with sync_playwright() as p:
    browser=p.chromium.launch()
    page=browser.new_page()
    page.add_init_script("""window.SpeechRecognition=class {
      constructor(){window.rec=this}
      start(){setTimeout(()=>this.onstart?.(),0)} abort(){}
      emit(t){this.onspeechstart?.();this.onresult?.({resultIndex:0,results:[{0:{transcript:t,confidence:.98},isFinal:true,length:1}]})}
    }""")
    page.goto("http://127.0.0.1:4183")
    page.get_by_label("Input method").select_option("browser")
    page.get_by_label("Spoken read-back").uncheck()
    page.get_by_role("button",name="Arm microphone").click()
    expect(page.get_by_text("Listening for start")).to_be_visible()
    def emit(text):
        page.evaluate("s=>window.rec.emit(s)", text)
    emit("Chakra start procedure")
    emit("Chakra mark this frame ascending colon six millimeters")
    pending=page.get_by_alt_text("Pending original frame").get_attribute("src")
    page.evaluate("window.rec.onerror({error:'audio-capture'})")
    expect(page.get_by_text("Mic off",exact=True)).to_be_visible()
    assert page.get_by_alt_text("Pending original frame").get_attribute("src")==pending
    page.get_by_role("button",name="Reconnect microphone · staff").click()
    expect(page.get_by_text("Listening",exact=True)).to_be_visible()
    emit("Chakra correct size to sixteen")
    emit("Chakra confirm finding")
    assert page.get_by_alt_text("Original bookmarked frame").get_attribute("src")==pending
    assert page.locator(".saved").count()==1
    expect(page.get_by_text("ascending colon · 16 mm",exact=True)).to_be_visible()
    browser.close()
    (out/"recovery.json").write_text(json.dumps({"result":"pass","method":"Browser speech-adapter fault injection; read-back disabled","draft_preserved_through_disconnect":True,"reconnected_by":"staff control","original_thumbnail_preserved":True,"confirmed_mm":16,"record_count":1},indent=2))
