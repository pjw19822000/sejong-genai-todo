"""시연 영상용 장면별 화면 녹화 (Playwright 비디오).

서버를 깨끗한 DB로 띄운 뒤 실행:
    rm -rf data && uvicorn app.main:app --app-dir src --port 8000 &
    python docs/video/record_scenes.py            # 전체
    python docs/video/record_scenes.py s05 s07    # 일부 장면만
결과: docs/video/scenes/sNN_*.mp4  (장면마다 한 파일, 1280x720)
AI 응답을 10초 넘게 기다린 구간은 앞 2.5초만 남기고 잘라 냅니다 (Claude 응답 시간이 매번 달라서).
장면을 더할 때: 아래에 함수 sNN_이름(r) 을 만들고 SCENES 에 넣은 뒤, scenes.json 에 같은 id 로 한 줄 추가.
"""
import shutil
import subprocess
import sys
import time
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
        self.t0 = time.time()
        self.waits = []  # (시작초, 끝초) — 10초 넘게 AI 응답을 기다린 구간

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
        start = time.time()
        self.p.wait_for_function(f"!document.querySelector('{btn}').disabled", timeout=AI_WAIT)
        end = time.time()
        if end - start > 10:
            self.waits.append((start - self.t0, end - self.t0))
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
    # 12주차 1교시: 업로드할 때 제목·부서·버전·열람 권한(메타데이터)을 함께 저장
    r.click("button[data-tab=docs]", 800)
    docs = [("course_notice.pdf", "과목 공지", "학과", "v1", "전체"),
            ("notice_security.txt", "정보보안 점검 공지", "정보보안팀", "v1", "전체"),
            ("notice_security_v2.txt", "정보보안 점검 공지", "정보보안팀", "v2", "전체"),
            ("hr_admin_only.txt", "조직 개편 검토안", "인사팀", "v1", "관리자")]
    for f, title, dept, ver, access in docs:
        r.p.set_input_files("#doc-file", str(ROOT / "samples" / f))
        r.type("#doc-title", title, delay=25)
        r.type("#doc-dept", dept, delay=25)
        r.type("#doc-ver", ver, delay=25)
        r.p.select_option("#doc-access", access)
        r.click("#doc-upload")
        r.wait_ai("#doc-upload")
    r.move("#doc-list")
    r.pause(2500)
    r.click("#doc-extract")
    r.wait_ai("#doc-extract")
    r.click("#doc-result details summary", 1500)
    r.p.mouse.wheel(0, 400)
    r.pause(4500)
    r.click("#doc-result .add-sel", 2500)
    r.p.mouse.wheel(0, -900)
    r.pause(1500)


def ask(r, q, role, wait=3500):
    r.p.select_option("#doc-role", role)
    r.type("#doc-q", q, delay=60)
    r.click("#doc-ask")
    r.wait_ai("#doc-ask")
    r.move("#doc-result")
    r.pause(wait)


def s09_ask(r):
    # 최신 버전 우선 + 출처(문서·버전·부서) / 같은 질문도 권한에 따라 다르게
    r.click("button[data-tab=docs]", 800)
    ask(r, "비밀번호 변경 마감이 언제야?", "전체", 4500)
    ask(r, "조직 개편 발표는 언제야?", "전체", 3500)
    ask(r, "조직 개편 발표는 언제야?", "", 4500)  # value "" = 관리자


def s10_agent(r):
    # 12주차 3교시 업무 자동화 에이전트: 계획 → 도구 실행 → 할 일·메일 초안(발송 없음) → 안전 점검
    r.click("button[data-tab=agent]", 800)
    r.move("#agent-goal")
    r.pause(1500)
    r.click("#agent-text", 300)
    r.p.fill("#agent-text", (ROOT / "samples" / "meeting_ops.txt").read_text(encoding="utf-8"))
    r.pause(1500)
    r.click("#agent-run")
    r.wait_ai("#agent-run")
    r.move("#agent-result")
    for _ in range(4):
        r.p.mouse.wheel(0, 330)
        r.pause(2600)


def s11_content(r):
    # 13주차: 1분 영상 대본(장면별) → 썸네일 프롬프트 V1~V4, 둘 다 자동 점검표가 함께 나옴
    r.click("button[data-tab=content]", 800)
    r.click("#ct-kind", 300)
    r.p.select_option("#ct-kind", "script")
    r.move("#ct-audience")
    r.pause(1500)
    r.click("#ct-run")
    r.wait_ai("#ct-run")
    r.move("#ct-result")
    r.p.mouse.wheel(0, 300)
    r.pause(3500)
    r.p.mouse.wheel(0, 400)
    r.pause(3000)
    r.p.mouse.wheel(0, -1500)
    r.p.select_option("#ct-kind", "thumbnail")
    r.click("#ct-run")
    r.wait_ai("#ct-run")
    r.move("#ct-result")
    r.p.mouse.wheel(0, 300)
    r.pause(3500)
    r.p.mouse.wheel(0, 400)
    r.pause(3000)


def s12_brief(r):
    r.pause(800)
    r.click("#brief-run")
    r.wait_ai("#brief-run")
    r.move("#brief")
    r.pause(5000)
    r.p.mouse.wheel(0, 400)
    r.pause(2500)


def seed_week14_todos(r):
    """14주차 추천 장면용 가상 할 일 7개를 API 로 넣습니다 (마감은 녹화하는 날 기준 상대 날짜)."""
    from datetime import date, timedelta
    today = date.today()
    rows = [("통계 과제 제출하기", 1, "high", "학업", 90), ("발표 자료 검토하기", 2, "medium", "학업", 40),
            ("팀 회의 준비하기", 1, "medium", "학업", 30), ("주간보고 메일 보내기", 0, "high", "업무", 20),
            ("기말 리포트 개요 쓰기", 9, "low", "학업", 50), ("영어 단어 복습하기", None, "low", "학업", 15),
            ("헬스장 등록 문의하기", 3, "low", "건강", 10)]
    for title, d, pr, cat, mins in rows:
        due = (today + timedelta(days=d)).isoformat() if d is not None else None
        r.p.request.post(URL + "/api/todos", data={"title": title, "due_date": due, "priority": pr,
                                                   "category": cat, "est_minutes": mins})
    r.p.reload()
    r.p.wait_for_timeout(1200)


def s13_week14(r):
    # 14주차: 조건 기반 추천(코드가 먼저 거름 → AI 가 이유와 함께 추천) → 후기 분석(반복 이슈 → 개선 할 일)
    seed_week14_todos(r)
    r.click("button[data-tab=rec]", 800)
    r.p.fill("#rc-min", "60")
    r.p.select_option("#rc-purpose", "학업")
    r.type("#rc-days", "3")
    r.type("#rc-exclude", "회의")
    r.click("#rc-run")
    r.wait_ai("#rc-run")
    r.move("#rc-result")
    r.pause(3000)
    r.p.mouse.wheel(0, 350)
    r.pause(3500)
    r.p.mouse.wheel(0, -2000)
    r.click("#rv-run")
    r.wait_ai("#rv-run")
    r.p.locator("#rv-result").scroll_into_view_if_needed()
    r.move("#rv-result")
    r.pause(3000)
    r.p.mouse.wheel(0, 400)
    r.pause(3000)
    r.p.mouse.wheel(0, 500)
    r.pause(3000)


SCENES = {"s04_crud": s04_crud, "s05_parse": s05_parse, "s07_meeting": s07_meeting,
          "s08_docs": s08_docs, "s09_ask": s09_ask, "s10_agent": s10_agent, "s11_content": s11_content,
          "s12_brief": s12_brief, "s13_week14": s13_week14}


def save_mp4(webm, out, waits, keep=2.5, tail=0.5):
    """webm → mp4 로 바꾸면서 긴 AI 대기 구간을 잘라 냅니다."""
    cuts = [(a + keep, b - tail) for a, b in waits if b - tail > a + keep]
    vf = "fps=30"
    if cuts:
        expr = "+".join(f"between(t,{a:.2f},{b:.2f})" for a, b in cuts)
        vf = f"select='not({expr})',setpts=N/FRAME_RATE/TB,fps=30"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(webm), "-vf", vf, "-c:v", "libx264",
                    "-pix_fmt", "yuv420p", "-crf", "20", "-an", str(out)], check=True)
    return cuts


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
            rec = Rec(page)
            fn(rec)
            video = page.video.path()
            ctx.close()
            cuts = save_mp4(video, OUT / f"{name}.mp4", rec.waits)
            shutil.rmtree(tmp, ignore_errors=True)
            print("recorded", name, "· 대기 구간 단축", [(round(a, 1), round(b, 1)) for a, b in cuts], flush=True)
        browser.close()


if __name__ == "__main__":
    main(sys.argv[1:])
