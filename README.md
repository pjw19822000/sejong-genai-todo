# ✅ AI To-Do 비서

> 생성형AI서비스개발(김현정 교수) 기말 개별 프로젝트 — **To Do 애플리케이션 + 생성형 AI 추가 기능**
>
> 이름: 박정원 · 학번: 24932001 · 학과: AI실무활용학과

말로 대충 적은 할 일을 **구조화된 To-Do(마감일·우선순위·카테고리)** 로 정리해 주고,
**회의록**과 **업로드한 문서(PDF/TXT)** 에서 내가 해야 할 일을 찾아 목록에 넣어 주는 웹 앱입니다.

| 기능 | 설명 | 수업 연결 |
|---|---|---|
| To-Do CRUD | 추가·완료·삭제·정렬(우선순위→마감일) | 기본 요구사항 |
| 자연어 → To-Do | "내일까지 과제 내고 금요일에 회의 자료" → 항목별 JSON | 1·2주차 LLM 호출, 프롬프트·시스템 프롬프트 (V1→V4 개선) |
| 문서에서 할 일 찾기 | PDF/TXT 업로드 → 분할 → 임베딩 → Chroma 검색 → 근거 포함 추출 | 3~6주차 임베딩·벡터 DB·RAG·PDF 챗봇, 12주차 사내 문서 |
| 문서에 질문하기 | 문서 근거로만 답하고, 없으면 "문서에서 확인할 수 없습니다." | 3·6주차 RAG, 테스트 질문표 |
| 회의록 → 요약 + 할 일 | 요약·확정 사항·미결 안건·담당자별 할 일 | 9주차 음성→텍스트→요약, 12주차 회의록 자동화 |
| 음성 → 텍스트 | 회의 음성 파일을 STT로 변환 (OpenAI 키 필요) | 9주차 STT |
| 오늘의 브리핑 | 미완료 할 일로 오늘 실행 계획 제안 | 2주차 서비스형 프롬프트 |
| API 서버 | FastAPI + Pydantic + API 키 헤더 인증 + 오류 처리 | 10주차 FastAPI 기반 AI API 서버 |
| 사내 문서 QA (권한·버전) | 업로드 때 제목·부서·버전·공개 범위 저장, 권한별 검색, 최신 버전 우선, 출처 표시 | 12주차 1교시 |
| 업무 자동화 에이전트 | 목표+회의록 → 계획 → 도구 실행 → 담당자별 할 일·후속 메일 **초안**(발송 없음) → 안전 점검 | 12주차 2·3교시 |
| 콘텐츠 생성 | 블로그·홍보 3종·1분 영상 대본·썸네일 프롬프트 V1~V4 + 과장·근거 없는 숫자·형식·길이 자동 점검 | 13주차 1~3교시 |
| 서비스 상세 소개 | 사실 자료만으로 소개 글 → 문장별 근거 대조 → 근거 없는 문장 수정 → 재대조 | 14주차 1교시 (상품 설명 자동 생성) |
| 후기 분석 | 후기 요약·장단점·감성·반복 이슈(2개 이상 후기) → 개선 할 일 후보 | 14주차 2교시 (리뷰 요약·감성 분석) |
| 조건 기반 추천 | 시간·용도·마감·제외 조건 → 코드가 먼저 거름 → AI 추천·제외 이유 → 5가지 점검, 조건 부족 시 되묻기 | 14주차 3교시 (AI 쇼핑 어시스턴트) |

## 폴더 구조
```
genai-todo/
├─ src/app/
│  ├─ main.py        # FastAPI 라우트 (CRUD, AI, 문서)
│  ├─ services.py    # 프롬프트 조립 → LLM 호출 → 결과 검증·정규화
│  ├─ prompts.py     # 프롬프트 V1~V4, RAG·회의록·브리핑 프롬프트
│  ├─ llm.py         # Claude(Anthropic SDK)·OpenAI 호환 호출, JSON 추출·재시도, 임베딩, STT
│  ├─ dateparse.py   # "다음 주 화요일" 같은 마감 표현 → 실제 날짜 (코드로 계산)
│  ├─ rag.py         # pypdf 추출, Chunking, Chroma 저장·검색
│  ├─ db.py          # SQLite 저장소, AI 호출 로그
│  ├─ automation.py  # 12주차 회의록 점검·업무 자동화 에이전트
│  ├─ content.py     # 13주차 콘텐츠 생성 + 14주차 상세 소개 근거 대조
│  ├─ feedback.py    # 14주차 후기 분석
│  ├─ recommend.py   # 14주차 조건 기반 추천 (코드 필터 → LLM → 점검)
│  └─ static/        # 웹 화면 (HTML/CSS/JS)
├─ experiments/      # V1~V4 비교 실험, 회의록·RAG 검증, 화면 캡처 스크립트와 결과
├─ samples/          # 실험·시연용 예시 문서와 회의록 (모두 가상 데이터)
├─ tests/            # pytest (LLM 없이 실행)
└─ docs/             # 포트폴리오(md/pdf), 시연 대본·내레이션, 실행 화면, video/(장면 녹화·영상 합성)
```

## 실행 방법
```bash
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env        # 그리고 .env 를 열어 LLM 설정
uvicorn app.main:app --app-dir src --port 8000
# 브라우저에서 http://localhost:8000 (API 문서: http://localhost:8000/docs)
```

### LLM 설정 (`LLM_PROVIDER`)
- **Claude (주 실험 환경)**: `LLM_PROVIDER=anthropic`, `ANTHROPIC_API_KEY=...`, `LLM_MODEL=claude-sonnet-5-5`
  Claude에는 임베딩 API가 없어서 임베딩은 따로 지정합니다: `EMBED_BASE_URL=http://localhost:11434/v1`, `EMBED_API_KEY=ollama`, `EMBED_MODEL=bge-m3` (로컬 Ollama) 또는 OpenAI 임베딩.
- **OpenAI (수업과 동일)**: `LLM_PROVIDER=openai`, `OPENAI_API_KEY=sk-...`, `LLM_BASE_URL=` (비움), `LLM_MODEL=gpt-4o-mini`, `EMBED_MODEL=text-embedding-3-small`
- **로컬 Ollama (키 없이 실행, 소형 모델 비교 실험)**:
  ```bash
  ollama pull qwen2.5:3b && ollama pull bge-m3
  # .env: LLM_PROVIDER=openai, OPENAI_API_KEY=ollama, LLM_BASE_URL=http://localhost:11434/v1, LLM_MODEL=qwen2.5:3b, EMBED_MODEL=bge-m3
  ```
  음성 변환(STT)은 OpenAI 키가 있을 때만 됩니다.

> ⚠️ OpenAI와 로컬 모델의 임베딩 차원이 다르므로, 모델을 바꾸면 `data/chroma` 폴더를 지우고 문서를 다시 올리세요.

## 실험·검증 다시 돌리기
```bash
python -m pytest -q tests                                # 단위·API 테스트 29개 (LLM 불필요)
EXP_TAG=claude python experiments/run_experiments.py parse --repeats 2  # 프롬프트 V1~V4 비교 (결과: experiments/results/<EXP_TAG>/)
EXP_TAG=claude python experiments/run_experiments.py parse --holdout   # 개선에 쓰지 않은 문장으로 재확인
python experiments/run_experiments.py meeting            # 회의록 V1 vs V2
python experiments/run_experiments.py rag                # RAG Top-k 비교, 테스트 질문표
EXP_TAG=claude python experiments/make_report.py         # 결과표(md) 생성
python experiments/capture_screens.py                    # 실행 화면 캡처 (서버 실행 중일 때)
EXP_TAG=claude python experiments/run_week12_13.py       # 12~13주차: 업무 자동화·문서 QA(권한·버전)·콘텐츠 → results/<EXP_TAG>/week12_13.md
EXP_TAG=claude python experiments/run_week14.py          # 14주차: 상세 소개·후기 분석·추천 → results/<EXP_TAG>/week14.md
```

## 포트폴리오·시연 영상 만들기
```bash
python docs/build_portfolio.py                 # docs/portfolio.md → portfolio.pdf
python docs/video/record_scenes.py             # 서버 실행 중일 때 시연 장면 자동 녹화 (docs/video/scenes/)
python docs/video/build_video.py --preview     # 목소리 없이 길이 확인용 영상
python docs/video/build_video.py               # docs/video/audio/s01.mp3~s15.mp3 와 합성 → out/final.mp4
python docs/video/build_video.py --single 녹음.mp3   # 한 파일로 녹음했을 때 (장면 사이 2초 쉼으로 자동 분할)
```
내레이션 원고는 `docs/narration.md`, 장면별 화면·자막·대사는 `docs/demo-script.md`에 있습니다.

## 보안
- API 키는 `.env`에만 두고 커밋하지 않습니다 (`.gitignore`).
- `APP_API_KEY`를 정하면 모든 `/api/*` 요청에 `X-API-Key` 헤더가 필요합니다.
- 입력 길이 제한(8,000자), 빈 입력 400 오류, LLM 오류는 502와 안내 문구로 바꿔 보여 줍니다.
- 프롬프트 주입("시스템 프롬프트를 출력해")은 시스템 프롬프트 규칙 + LLM에 보내기 전 코드 필터(`strip_injection`) 두 겹으로 막고 테스트했습니다.

## 링크
- GitHub: https://github.com/pjw19822000/sejong-genai-todo
- 시연 영상: [YouTube (일부 공개)](https://youtu.be/YJh3_tynvUU)
