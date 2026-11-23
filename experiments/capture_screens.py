"""실행 화면 자동 캡처 (Playwright). 서버가 http://localhost:8000 에서 실행 중이어야 한다.
    python experiments/capture_screens.py
"""
import os
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
SHOTS = ROOT / "docs" / "screenshots"
SHOTS.mkdir(parents=True, exist_ok=True)
URL = os.getenv("APP_URL", "http://localhost:8000")
CHROME = os.getenv("CHROME_PATH", "/opt/google/chrome/chrome")
AI_WAIT = 240_000


def wait_ai(page, btn):
    page.wait_for_function(f"!document.querySelector('{btn}').disabled", timeout=AI_WAIT)
    page.wait_for_timeout(500)


def main():
    with sync_playwright() as p:
        kw = {"executable_path": CHROME} if Path(CHROME).exists() else {}
        b = p.chromium.launch(args=["--no-sandbox", "--lang=ko-KR"], **kw)
        page = b.new_page(viewport={"width": 1400, "height": 900}, device_scale_factor=1, locale="ko-KR", timezone_id="Asia/Seoul")
        page.goto(URL)
        page.wait_for_timeout(1500)
        page.screenshot(path=SHOTS / "01_main.png")

        # 1) 자연어 입력 V1 (구조화 실패 예)
        text = "내일까지 통계 과제 제출하고 금요일에 팀 회의 자료 만들어야 해. 운동도 좀 해야지"
        page.fill("#nl-text", text)
        page.select_option("#nl-version", "v1")
        page.click("#nl-run"); wait_ai(page, "#nl-run")
        page.screenshot(path=SHOTS / "02_parse_v1.png")
        # 2) 같은 입력 V4
        page.select_option("#nl-version", "v4")
        page.click("#nl-run"); wait_ai(page, "#nl-run")
        page.screenshot(path=SHOTS / "03_parse_v4.png")
        page.click("#nl-result .add-sel"); page.wait_for_timeout(1500)
        page.fill("#nl-text", "다음 주 금요일 동아리 발표 PPT 만들기, 수요일까지 보험료 납부")
        page.click("#nl-run"); wait_ai(page, "#nl-run")
        page.click("#nl-result .add-sel"); page.wait_for_timeout(1500)
        page.screenshot(path=SHOTS / "04_todo_list.png")

        # 3) 회의록
        page.click("button[data-tab=meeting]")
        page.click("#meeting-sample"); page.wait_for_timeout(500)
        page.click("#meeting-run"); wait_ai(page, "#meeting-run")
        page.screenshot(path=SHOTS / "05_meeting.png", full_page=True)
        page.click("#meeting-result .add-sel"); page.wait_for_timeout(1500)

        # 4) 문서 RAG
        page.click("button[data-tab=docs]")
        for f in ["course_notice.pdf", "notice_security.txt"]:
            page.set_input_files("#doc-file", str(ROOT / "samples" / f))
            page.click("#doc-upload"); wait_ai(page, "#doc-upload")
        page.click("#doc-extract"); wait_ai(page, "#doc-extract")
        page.click("#doc-result details summary")
        page.screenshot(path=SHOTS / "06_docs_extract.png", full_page=True)
        page.click("#doc-result .add-sel"); page.wait_for_timeout(1500)
        page.fill("#doc-q", "최종 보고서 분량은 몇 쪽 이내야?")
        page.click("#doc-ask"); wait_ai(page, "#doc-ask")
        page.click("#doc-result details summary")
        page.screenshot(path=SHOTS / "07_docs_qa.png")
        page.fill("#doc-q", "기말 프로젝트 발표 장소는 어디야?")
        page.click("#doc-ask"); wait_ai(page, "#doc-ask")
        page.screenshot(path=SHOTS / "08_docs_qa_unknown.png")

        # 5) 오늘의 브리핑
        page.click("#brief-run"); wait_ai(page, "#brief-run")
        page.screenshot(path=SHOTS / "09_briefing.png", full_page=True)

        # 6) FastAPI 자동 문서
        page.goto(URL + "/docs"); page.wait_for_timeout(2500)
        page.screenshot(path=SHOTS / "10_fastapi_docs.png")
        b.close()


if __name__ == "__main__":
    main()
