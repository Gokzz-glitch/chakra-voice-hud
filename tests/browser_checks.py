"""Run against the Docker HUD with Playwright Chromium and optional generated PCM fixtures."""
import argparse
import json
import os
import time
import wave
from pathlib import Path
from urllib.request import Request, urlopen
from playwright.sync_api import sync_playwright, expect

parser=argparse.ArgumentParser()
parser.add_argument("--base", default="http://127.0.0.1:4183")
parser.add_argument("--evidence", type=Path, default=Path("evidence"))
parser.add_argument("--samples", type=Path)
args=parser.parse_args()
out=args.evidence.resolve()
out.mkdir(parents=True, exist_ok=True)
base=args.base
results=json.loads((out/"browser-results.json").read_text()) if os.environ.get("CHAKRA_TEST_MODE")=="live" and (out/"browser-results.json").exists() else {}
def write():
    (out/"browser-results.json").write_text(json.dumps(results, indent=2), encoding="utf-8")

def browser_matrix(p):
    browser=p.chromium.launch(args=["--autoplay-policy=no-user-gesture-required"])
    desk=browser.new_context(viewport={"width":1365,"height":875},record_video_dir=str(out/"recordings"),
                             record_video_size={"width":1364,"height":874})
    page=desk.new_page()
    errors=[]
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(base)
    page.get_by_label("Input method").select_option("replay")
    page.screenshot(path=str(out/"desktop-setup.png"))
    page.get_by_role("button", name="Play guided demo").click()
    expect(page.get_by_role("heading",name="Case closed")).to_be_visible(timeout=58000)
    expect(page.get_by_text("ascending colon · 16 mm",exact=True)).to_be_visible()
    expect(page.get_by_text("Note · biopsy taken",exact=True)).to_be_visible()
    page.screenshot(path=str(out/"completed-case.png"),full_page=True)
    assert not errors,errors
    results["guided_replay"]={"result":"pass","case":"MDU-017","confirmed_findings":1,"size_mm":16,"note":"biopsy taken","javascript_errors":errors}
    page.get_by_role("button", name="Set up another case").click()
    page.get_by_label("Demo case").select_option("1")
    expect(page.get_by_text("MDU-024",exact=True)).to_be_visible()
    results["case_reset"]="pass"
    video=page.video
    desk.close()
    video.save_as(str(out/"guided-replay.webm"))
    mobile=browser.new_context(viewport={"width":390,"height":844},is_mobile=True,has_touch=True)
    phone=mobile.new_page()
    phone.goto(base)
    phone.get_by_role("button",name="Arm microphone").wait_for()
    assert phone.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    phone.screenshot(path=str(out/"mobile-setup.png"),full_page=True)
    results["mobile_layout"]={"result":"pass","viewport":"390x844","horizontal_overflow":False,"device":"emulated Chromium"}
    deck=browser.new_page()
    deck.goto(base+"/idea-deck.html")
    expect(deck.locator(".slide")).to_have_count(7)
    deck.pdf(path=str(out/"CHAKRA-Voice-HUD-idea-deck.pdf"),print_background=True,prefer_css_page_size=True)
    mobile.close()
    browser.close()
    write()

def live_audio(p,samples):
    order=[(1,"room"),(4,"unaddressed"),(8,"start"),(15,"frame"),(28,"correct"),(42,"confirm"),(50,"history"),(61,"end"),(75,"close")]
    expected={"room":"","unaddressed":"","start":"chakra start procedure","frame":"chakra mark this frame ascending colon six millimeters","correct":"chakra correct size to sixteen","confirm":"chakra confirm finding","history":"chakra check prior pathology","end":"chakra end procedure","close":"chakra confirm close"}
    mixed=bytearray(b"\0"*(82*32000))
    api=[]
    for at,key in order:
        audio=(samples/(key+".pcm")).read_bytes()
        r=json.load(urlopen(Request(base+"/api/recognize",data=audio,headers={"Content-Type":"application/octet-stream"})))
        assert r["text"]==expected[key],(key,r)
        api.append({"fixture":key,**r})
        mixed[at*32000:at*32000+len(audio)]=audio
    results["offline_recognition"]=api
    wav=out/"synthetic-microphone.wav"
    with wave.open(str(wav),"wb") as f:
        f.setparams((1,2,16000,0,"NONE","not compressed"))
        f.writeframes(mixed)
    browser=p.chromium.launch(args=["--use-fake-ui-for-media-stream","--use-fake-device-for-media-stream","--use-file-for-fake-audio-capture="+str(wav),"--autoplay-policy=no-user-gesture-required"])
    ctx=browser.new_context(permissions=["microphone"],viewport={"width":1280,"height":800})
    ctx.add_init_script("Object.defineProperty(window.speechSynthesis, 'getVoices', {value:()=>[]})")
    page=ctx.new_page()
    events=[]
    def receipt(r):
        if "/api/recognize" in r.url or "/api/readback" in r.url:
            events.append({"at_s":round(time.monotonic()-t,1),"route":r.url.rsplit("/",1)[1],"status":r.status,
                           "result":r.json() if r.url.endswith("recognize") and r.ok else ""})
    t=time.monotonic()
    page.on("response",receipt)
    page.goto(base)
    page.get_by_role("button",name="Arm microphone").click()
    try:
        expect(page.get_by_role("heading",name="Case closed")).to_be_visible(timeout=88000)
        expect(page.get_by_text("ascending colon · 16 mm",exact=True)).to_be_visible()
        expect(page.locator(".history p")).to_have_text("The 2025 pathology record says tubular adenoma.")
        assert page.locator(".saved").count()==1
        results["microphone_browser"]={"result":"pass","method":"File-fed microphone, Windows synthesized speech, real AudioWorklet, local decoder and HTTP read-back. No browser interaction after staff arm.","events":events}
        page.screenshot(path=str(out/"microphone-case-closed.png"),full_page=True)
    except Exception:
        results["microphone_browser"]={"result":"fail","events":events,"visible_text":page.locator("body").inner_text()}
        raise
    finally:
        write()
        browser.close()

with sync_playwright() as playwright:
    if os.environ.get("CHAKRA_TEST_MODE")!="live":
        browser_matrix(playwright)
    if args.samples:
        live_audio(playwright,args.samples)

