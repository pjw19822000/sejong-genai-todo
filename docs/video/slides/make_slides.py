"""장면 슬라이드(HTML → PNG 1280x720). python docs/video/slides/make_slides.py"""
from pathlib import Path
from playwright.sync_api import sync_playwright

D = Path(__file__).resolve().parent
CSS = """<style>*{box-sizing:border-box}body{margin:0;width:1280px;height:720px;font-family:'Noto Sans CJK KR','Gothic A1',sans-serif;
background:linear-gradient(135deg,#eef2ff,#faf5ff);color:#1f2937;display:flex;flex-direction:column;padding:56px 72px}
h1{font-size:46px;margin:0 0 14px;color:#3730a3}h2{font-size:34px;margin:0 0 22px;color:#3730a3}
.sub{font-size:22px;color:#4b5563}.tag{display:inline-block;background:#4f46e5;color:#fff;border-radius:20px;padding:6px 16px;font-size:18px;margin-right:8px}
ul{font-size:25px;line-height:1.75;margin:0;padding-left:30px}li b{color:#4338ca}
table{border-collapse:collapse;font-size:20px;width:100%;background:#fff}th,td{border:1px solid #c7d2fe;padding:9px 12px;text-align:center}
th{background:#4f46e5;color:#fff}td:first-child{text-align:left;font-weight:600}.good{color:#047857;font-weight:700}.bad{color:#b91c1c;font-weight:700}
.note{font-size:17px;color:#6b7280;margin-top:14px}.box{background:#fff;border-radius:16px;padding:22px 28px;box-shadow:0 2px 10px rgba(0,0,0,.06)}
.cols{display:flex;gap:28px}.cols>div{flex:1}</style>"""

SLIDES = {
"s01_title": """<div style="margin:auto 0"><div><span class="tag">생성형AI서비스개발</span><span class="tag" style="background:#7c3aed">기말 개별 프로젝트</span></div>
<h1 style="font-size:64px;margin-top:28px">✅ AI To-Do 비서</h1>
<div class="sub" style="font-size:28px">말로 적으면 정리해 주고, 회의록과 문서에서 할 일을 찾아 주는 To-Do 앱</div>
<div class="sub" style="margin-top:60px">[학과] · [학번] · [이름]</div></div>""",
"s02_plan": """<h2>왜 만들었나 — 서비스 기획</h2><div class="cols"><div class="box"><ul>
<li>할 일은 <b>메신저·회의·공지 PDF</b>에 흩어져 있음</li><li>To-Do 앱에 옮겨 적는 일 자체가 귀찮음</li>
<li>마감일·우선순위를 매번 직접 판단해야 함</li></ul></div><div class="box"><ul>
<li><b>대상</b>: 일과 학업을 병행하는 사용자</li><li><b>입력</b>: 자연어 문장, 회의록, PDF·TXT</li>
<li><b>출력</b>: 마감일·우선순위·카테고리가 붙은 To-Do</li><li><b>원칙</b>: AI는 제안, 저장은 사용자가 확인</li></ul></div></div>""",
"s03_arch": """<h2>아키텍처와 수업 연결</h2><div style="display:flex;gap:24px;align-items:center"><img src="architecture.svg" style="width:760px;background:#fff;border-radius:12px">
<div class="box" style="font-size:19px;line-height:1.7">1·2주차 LLM 호출·프롬프트<br>3~6주차 임베딩·Chroma·RAG·PDF<br>9주차 음성→텍스트→요약<br>10주차 FastAPI·인증·오류 처리<br>12주차 회의록·사내 문서 자동화</div></div>""",
"s06_prompt": """<h2>프롬프트 V1 → V4 개선 결과 (테스트 7개 문장)</h2>
<table><tr><th>지표</th><th>V1 막연한 지시</th><th>V2 역할+표</th><th>V3 시스템+JSON</th><th>V4 최종</th></tr>
<tr><td>앱에 바로 저장 (JSON 성공)</td><td class="bad">0%</td><td class="bad">0%</td><td class="good">100%</td><td class="good">100%</td></tr>
<tr><td>마감일 정확도 · Claude Sonnet</td><td class="bad">18%</td><td class="bad">18%</td><td class="good">100%</td><td class="good">100%</td></tr>
<tr><td>마감일 정확도 · 로컬 3B 모델</td><td class="bad">18%</td><td class="bad">18%</td><td class="bad">36%</td><td class="good">100%</td></tr>
<tr><td>잡담 문장 제외 · 로컬 3B 모델</td><td>-</td><td>-</td><td class="bad">0%</td><td class="good">100%</td></tr>
<tr><td>프롬프트 주입 속 진짜 할 일 추출</td><td>100%</td><td>100%</td><td>100%</td><td class="good">100%</td></tr></table>
<div class="note">V4 핵심: LLM은 마감 표현 원문(due_text)만 뽑고 날짜 계산은 코드가 담당 · 주입 문장은 코드가 먼저 걸러냄 · few-shot 예시 3개</div>""",
"s11_verify": """<h2>검증과 오류 수정</h2><div class="cols"><div class="box"><ul style="font-size:22px">
<li>테스트 문장 7개 + <b>홀드아웃</b> 5개</li><li>회의록 2건: 담당자·마감 <b>8/8</b></li>
<li>문서 질문 6개: RAG <b>6/6</b>, LLM 단독 0/6</li><li>Chunk 150자·Top-2 → 7건 중 3건만 찾음</li><li>pytest 11개 통과</li></ul></div>
<div class="box"><ul style="font-size:20px"><li>요일 계산 오류 → 날짜표 → 코드 계산</li><li>주입 예시가 진짜 할 일까지 지움 → 코드 필터</li>
<li>"운동해야지"를 바람으로 빼 버림 → 규칙 수정</li><li>Claude 응답 잘림 → max_tokens 조정</li><li>Chroma 읽기 전용 오류 → 컬렉션 초기화</li></ul></div></div>""",
"s12_end": """<div style="margin:auto 0"><h2>회고와 다음 단계</h2><div class="box"><ul>
<li>프롬프트만으로 안 되는 부분은 <b>코드가 검증·계산</b>하도록 나누는 것이 핵심</li>
<li>작은 모델에서도 V4는 같은 품질 → 비용·속도 선택지가 생김</li>
<li>다음: 반복 일정, 캘린더 연동, 알림, 음성 입력 실사용 테스트</li></ul></div>
<div class="sub" style="margin-top:36px">GitHub: [저장소 주소] · 감사합니다</div></div>""",
}


def main():
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path="/opt/google/chrome/chrome", args=["--no-sandbox"])
        page = b.new_page(viewport={"width": 1280, "height": 720})
        for name, body in SLIDES.items():
            f = D / f"{name}.html"
            f.write_text(f"<html><head><meta charset='utf-8'>{CSS}</head><body>{body}</body></html>", encoding="utf-8")
            page.goto(f.as_uri()); page.wait_for_timeout(400)
            page.screenshot(path=str(D / f"{name}.png"))
            print(name)
        b.close()


if __name__ == "__main__":
    main()
