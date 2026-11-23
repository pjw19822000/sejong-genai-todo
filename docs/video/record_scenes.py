"""시연 영상용 장면별 화면 녹화 (Playwright 비디오).

서버를 깨끗한 DB로 띄운 뒤 실행:
    rm -rf data && uvicorn app.main:app --app-dir src --port 8000 &
    python docs/video/record_scenes.py            # 전체
    python docs/video/record_scenes.py s05 s07    # 일부 장면만
결과: docs/video/scenes/sNN_*.webm  (장면마다 한 파일, 1280x720)
"""
import shutil
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(__file__).resolve().parent / "scenes"
URL = "http://localhost:8000"
CHROME = "/opt/google/chrome/chrome"
W, H = 1280, 720
AI_WAIT = 240_000

# 녹화 화면에 마우스 위치를 보이게 하는 가짜 커서
CURSOR_JS = """
(() => { if (window.__cur) return; const c = document.createElement('div'); window.__cur = c;
c.style.cssText = 'position:fixed;width:22px;height:22px;border-radius:50%;background:rgba(239,68,68,.55);border:2px solid #fff;box-shadow:0 0 6px rgba(0,0,0,.4);pointer-events:none;z-index:99999;left:-50px;top:-50px;transform:translate(-50%,-50%);transition:transform .1s';
document.addEventListener('DOMContentLoaded', () => document.body.appendChild(c)); if (document.body) document.body.appendChild(c);
document.addEventListener('mousemove', e => { c.style.left = e.clientX + 'px'; c.style.top = e.clientY + 'px'; }, true);
document.addEventListener('mousedown', () => c.style.transform = 'translate(-50%,-50%) scale(.7)', true);
document.addEventListener('mouseup', () => c.style.transform = 'translate(-50%,-50%) scale(1)', true); })();
"""


class Rec:
    def __init__(self, page):
        self.p = page

    def move(self, sel):
        box = self.p.locator(sel).first.bounding_box()
        self.p.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2, steps=18)
        self.p.wait_for_timeout(250)

    def click(self, sel, pause=600):
        self.p.locator(sel).first.scroll_into_view_if_needed()
        self.move(sel)
        self.p.locator(sel).first.click()
        self.p.wait_for_timeout(pause)

    def type(self, sel, text, delay=45):
        self.click(sel, 200)
        self.p.locator(sel).first.fill("")
        self.p.locator(sel).first.type(text, delay=delay)
        self.p.wait_for_timeout(500)

    def wait_ai(self, btn):
        self.p.wait_for_function(f"!document.querySelector('{btn}').disabled", timeout=AI_WAIT)
        self.p.wait_for_timeout(1500)

    def pause(self, ms):
        self.p.wait_for_timeout(ms)


# ── 장면 정의 ──────────────────────────────────────────────
def s04_crud(r):
    r.pause(1500)
    r.type("#add-title", "도서관 책 반납하기")
    r.p.fill("#add-due", "2026-11-25")
    r.p.select_option("#add-pr", "medium")
    r.click("#add-form button.primary", 1200)
    r.type("#add-title", "부모님께 안부 전화")
    r.p.select_option("#add-pr", "low")
    r.click("#add-form button.primary", 1200)
    r.click("#todo-list .todo:last-child .chk", 1500)
    r.click("#show-done", 1200)
    r.click("#show-done", 1200)
    r.click("#todo-list .todo:last-child .del", 1500)
    r.pause(1500)


def s05_parse(r):
    r.pause(1000)
    r.type("#nl-text", "내일까지 통계 과제 제출하고 금요일에 팀 회의 자료 만들어야 해. 운동도 좀 해야지", delay=55)
    r.click("#nl-version")
    r.p.select_option("#nl-version", "v1")
    r.click("#nl-run")
    r.wait_ai("#nl-run")
    r.move("#nl-result")
    r.pause(4000)
    r.p.select_option("#nl-version", "v4")
    r.click("#nl-version", 400)
    r.click("#nl-run")
    r.wait_ai("#nl-run")
    r.move("#nl-result .card")
    r.pause(4000)
    r.click("#nl-result .add-sel", 2500)
    r.pause(2000)


def s07_meeting(r):
    r.click("button[data-tab=meeting]", 800)
    r.click("#meeting-sample", 1200)
    r.p.locator("#meeting-text").evaluate("e => e.scrollTop = e.scrollHeight")
    r.pause(2000)
    r.click("#meeting-run")
    r.wait_ai("#meeting-run")
    r.p.mouse.wheel(0, 350)
    r.pause(4500)
    r.click("#meeting-result .add-sel", 2500)
    r.p.mouse.wheel(0, -800)
    r.pause(2000)


def s08_docs(r):
    r.click("button[data-tab=docs]", 800)
    for f in ["course_notice.pdf", "notice_security.txt"]:
        r.p.set_input_files("#doc-file", str(ROOT / "samples" / f))
        r.click("#doc-upload")
        r.wait_ai("#doc-upload")
    r.pause(1000)
    r.click("#doc-extract")
    r.wait_ai("#doc-extract")
    r.click("#doc-result details summary", 1500)
    r.p.mouse.wheel(0, 400)
    r.pause(4500)
    r.click("#doc-result .add-sel", 2500)
    r.p.mouse.wheel(0, -900)
    r.pause(1500)


def s09_ask(r):
    r.click("button[data-tab=docs]", 800)
    r.type("#doc-q", "최종 보고서 분량은 몇 쪽 이내야?", delay=60)
    r.click("#doc-ask")
    r.wait_ai("#doc-ask")
    r.click("#doc-result details summary", 1200)
    r.pause(3500)
    r.type("#doc-q", "기말 프로젝트 발표 장소는 어디야?", delay=60)
    r.click("#doc-ask")
    r.wait_ai("#doc-ask")
    r.pause(3500)


def s10_brief(r):
    r.pause(800)
    r.click("#brief-run")
    r.wait_ai("#brief-run")
    r.move("#brief")
    r.pause(5000)
    r.p.mouse.wheel(0, 400)
    r.pause(2500)


SCENES = {"s04_crud": s04_crud, "s05_parse": s05_parse, "s07_meeting": s07_meeting,
          "s08_docs": s08_docs, "s09_ask": s09_ask, "s10_brief": s10_brief}


def main(selected):
    OUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=CHROME, args=["--no-sandbox", "--lang=ko-KR"])
        for name, fn in SCENES.items():
            if selected and not any(name.startswith(s) for s in selected):
                continue
            tmp = OUT / f"_tmp_{name}"
            ctx = browser.new_context(viewport={"width": W, "height": H}, record_video_dir=str(tmp),
                                      record_video_size={"width": W, "height": H}, locale="ko-KR", timezone_id="Asia/Seoul")
            ctx.add_init_script(CURSOR_JS)
            page = ctx.new_page()
            page.goto(URL)
            page.wait_for_timeout(1200)
            fn(Rec(page))
            video = page.video.path()
            ctx.close()
            shutil.move(video, OUT / f"{name}.webm")
            shutil.rmtree(tmp, ignore_errors=True)
            print("recorded", name, flush=True)
        browser.close()


if __name__ == "__main__":
    main(sys.argv[1:])
