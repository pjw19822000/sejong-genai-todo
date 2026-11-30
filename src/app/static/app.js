// AI To-Do 비서 프론트엔드 (순수 JS)
const $ = (s) => document.querySelector(s);
const PR = { high: "높음", medium: "보통", low: "낮음" };
const SRC = { manual: "직접", ai: "AI", doc: "문서", meeting: "회의록" };
const today = new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 10);
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

// 아주 간단한 마크다운 → HTML (굵게, 목록)
function md(text) {
  const lines = esc(text).split("\n").map((l) => l.replace(/\*\*(.+?)\*\*/g, "<b>$1</b>"));
  return lines.map((l) => /^\s*([-*]|\d+\.)\s+/.test(l) ? `<div class="li">• ${l.replace(/^\s*([-*]|\d+\.)\s+/, "")}</div>` : (l.trim() ? `<div>${l}</div>` : "")).join("");
}

async function api(path, opts = {}) {
  const headers = opts.body instanceof FormData ? {} : { "Content-Type": "application/json" };
  const key = localStorage.getItem("appKey");
  if (key) headers["X-API-Key"] = key;
  const res = await fetch(path, { ...opts, headers: { ...headers, ...(opts.headers || {}) } });
  if (res.status === 401) {
    const k = prompt("서버 API 키를 입력하세요");
    if (k) { localStorage.setItem("appKey", k); return api(path, opts); }
  }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || `요청 실패 (${res.status})`);
  return data;
}
function toast(msg) { const t = $("#toast"); t.textContent = msg; t.classList.add("show"); setTimeout(() => t.classList.remove("show"), 2200); }
async function busy(btn, fn) {
  const label = btn.textContent; btn.disabled = true; btn.textContent = "AI 처리 중…";
  try { await fn(); } catch (e) { toast("⚠️ " + e.message); } finally { btn.disabled = false; btn.textContent = label; }
}

// ── 할 일 목록 ──
async function loadTodos() {
  const items = await api(`/api/todos?include_done=${$("#show-done").checked}`);
  const open = items.filter((t) => !t.done).length;
  $("#count").textContent = `미완료 ${open}개 / 전체 ${items.length}개`;
  $("#todo-list").innerHTML = items.map((t) => {
    const overdue = t.due_date && !t.done && t.due_date < today;
    return `<li class="todo ${t.done ? "done" : ""}" data-id="${t.id}">
      <input type="checkbox" class="chk" ${t.done ? "checked" : ""}>
      <div><div class="t-title">${esc(t.title)} <span class="src">${SRC[t.source] || esc(t.source)}</span></div>
      <div class="t-meta">${t.due_date ? `<span class="${overdue ? "overdue" : ""}">📅 ${t.due_date}${overdue ? " (지남)" : ""}</span>` : "📅 마감 없음"}
       · ${esc(t.category)}${t.est_minutes ? ` · ⏱ ${t.est_minutes}분` : ""}${t.reason ? ` · ${esc(t.reason)}` : ""}</div></div>
      <span class="pr ${t.priority}">${PR[t.priority]}</span>
      <button class="del" title="삭제">✕</button></li>`;
  }).join("") || `<li class="muted" style="padding:10px">아직 할 일이 없어요. 왼쪽에서 AI로 추가해 보세요.</li>`;
}
$("#todo-list").addEventListener("click", async (e) => {
  const li = e.target.closest(".todo"); if (!li) return;
  const id = li.dataset.id;
  if (e.target.classList.contains("chk")) await api(`/api/todos/${id}`, { method: "PATCH", body: JSON.stringify({ done: e.target.checked }) });
  if (e.target.classList.contains("del")) await api(`/api/todos/${id}`, { method: "DELETE" });
  loadTodos();
});
$("#show-done").onchange = loadTodos;
$("#add-form").onsubmit = async (e) => {
  e.preventDefault();
  const title = $("#add-title").value.trim(); if (!title) return;
  await api("/api/todos", { method: "POST", body: JSON.stringify({ title, due_date: $("#add-due").value || null, priority: $("#add-pr").value }) });
  $("#add-title").value = ""; $("#add-due").value = ""; loadTodos();
};

// ── AI 결과(할 일 후보) 미리보기 → 선택 추가 ──
function renderCandidates(el, tasks, extraHtml = "") {
  if (!tasks.length) { el.innerHTML = extraHtml + `<div class="card muted">추출된 할 일이 없습니다.</div>`; return; }
  el.innerHTML = extraHtml + `<div class="card"><h4>AI가 찾은 할 일 ${tasks.length}개 — 확인 후 추가하세요</h4>
    ${tasks.map((t, i) => `<div class="row"><input type="checkbox" checked data-i="${i}">
      <span class="pr ${t.priority}">${PR[t.priority]}</span>
      <b>${esc(t.title)}</b><span class="muted">${t.due_date || "마감 없음"} · ${esc(t.category)}${t.owner ? " · 담당 " + esc(t.owner) : ""}</span></div>
      ${t.reason ? `<div class="muted" style="margin-left:28px">↳ ${esc(t.reason)}</div>` : ""}`).join("")}
    <div class="row"><button class="primary add-sel">선택한 항목 추가</button></div></div>`;
  el.querySelector(".add-sel").onclick = async () => {
    const picks = [...el.querySelectorAll("input[data-i]:checked")].map((c) => tasks[+c.dataset.i]);
    for (const t of picks) { const { owner, ...rest } = t; await api("/api/todos", { method: "POST", body: JSON.stringify(rest) }); }
    toast(`${picks.length}개 추가했어요`); el.innerHTML = ""; loadTodos();
  };
}

$("#nl-run").onclick = (e) => busy(e.target, async () => {
  const text = $("#nl-text").value; const version = $("#nl-version").value;
  const r = await api("/api/ai/parse", { method: "POST", body: JSON.stringify({ text, version }) });
  const info = `<div class="muted">프롬프트 ${r.version.toUpperCase()} · JSON ${r.json_ok ? "성공" : "실패"} · ${r.latency}초</div>`;
  if (!r.json_ok) { $("#nl-result").innerHTML = info + `<div class="card"><h4>AI 원본 응답 (구조화 실패 → 자동 등록 불가)</h4><pre>${esc(r.raw)}</pre></div>`; return; }
  renderCandidates($("#nl-result"), r.tasks, info);
});

// ── 회의록 ──
$("#meeting-sample").onclick = async () => { $("#meeting-text").value = await (await fetch("/static/sample_meeting.txt")).text(); };
$("#stt-run").onclick = (e) => busy(e.target, async () => {
  const f = $("#audio-file").files[0]; if (!f) throw new Error("음성 파일을 선택하세요");
  const fd = new FormData(); fd.append("file", f);
  const r = await api("/api/ai/transcribe", { method: "POST", body: fd });
  $("#meeting-text").value = r.text;
});
$("#meeting-run").onclick = (e) => busy(e.target, async () => {
  const r = await api("/api/ai/meeting", { method: "POST", body: JSON.stringify({ text: $("#meeting-text").value }) });
  const head = `<div class="card"><h4>📝 회의 요약</h4>${esc(r.summary)}
    ${r.decisions?.length ? `<h4 style="margin-top:8px">확정 사항</h4><ul>${r.decisions.map((d) => `<li>${esc(d)}</li>`).join("")}</ul>` : ""}
    ${r.open_issues?.length ? `<h4>미결 안건</h4><ul>${r.open_issues.map((d) => `<li>${esc(d)}</li>`).join("")}</ul>` : ""}
    <div class="muted">${r.latency}초</div></div>${checksHtml("✅ 품질 점검 (원문 대조)", (r.checks || []).map((c) => ({ check: `${c.owner} · ${c.item}`, ok: c.ok, detail: c.ok ? `마감 ${c.due}` : c.issues.join(", ") })))}`;
  renderCandidates($("#meeting-result"), r.action_items, head);
});

// ── 문서 RAG ──
async function loadDocs() {
  const docs = await api("/api/docs");
  $("#doc-list").innerHTML = docs.map((d) => `<li>${esc(d.title || d.doc_name)} <span class="tag">${esc(d.version)}</span>${d.latest ? "" : '<span class="tag">구버전</span>'}
    <span class="muted">${esc(d.department)} · 공개: ${esc(d.access)} · ${d.chunks}개 조각</span></li>`).join("") || `<li class="muted">업로드된 문서 없음</li>`;
}
$("#doc-upload").onclick = (e) => busy(e.target, async () => {
  const f = $("#doc-file").files[0]; if (!f) throw new Error("파일을 선택하세요");
  const fd = new FormData(); fd.append("file", f);
  fd.append("title", $("#doc-title").value); fd.append("department", $("#doc-dept").value);
  fd.append("version", $("#doc-ver").value || "v1"); fd.append("access", $("#doc-access").value);
  const r = await api("/api/docs", { method: "POST", body: fd });
  toast(`${r.doc_name}: ${r.chunks}개 조각 저장`); loadDocs();
});
const hitsHtml = (hits) => hits.length ? `<details><summary class="muted">검색된 근거 ${hits.length}개 보기</summary>${hits.map((h, i) => `<div class="hit">[${i + 1}] ${esc(h.title || h.doc_name)} ${esc(h.version || "")}${h.outdated ? " (구버전)" : ""} · ${esc(h.department || "")} · p.${h.page} · 유사도 ${h.score}<br>${esc(h.text.slice(0, 160))}…</div>`).join("")}</details>` : "";
$("#doc-extract").onclick = (e) => busy(e.target, async () => {
  const r = await api("/api/docs/extract", { method: "POST", body: JSON.stringify({ top_k: +$("#doc-k").value }) });
  renderCandidates($("#doc-result"), r.tasks, `<div class="muted">${r.latency ?? "-"}초</div>${hitsHtml(r.hits)}`);
});
$("#doc-ask").onclick = (e) => busy(e.target, async () => {
  const role = $("#doc-role").value || null;
  const r = await api("/api/docs/ask", { method: "POST", body: JSON.stringify({ question: $("#doc-q").value, top_k: +$("#doc-k").value, role }) });
  const src = (r.sources || []).length ? `<div class="muted">📎 출처: ${r.sources.map(esc).join(" / ")}</div>` : "";
  const notes = (r.notes || []).map((n) => `<div class="bad" style="font-size:13px">${esc(n)}</div>`).join("");
  $("#doc-result").innerHTML = `<div class="card"><h4>💬 답변 <span class="muted">(권한: ${esc(role || "관리자")})</span></h4>${esc(r.answer)}${src}${notes}<div class="muted">${r.latency}초</div>${hitsHtml(r.hits)}</div>`;
});

// ── 점검표 공통 ──
function checksHtml(title, rows) {
  if (!rows.length) return "";
  const mark = (ok) => ok === null ? '<span class="na">👀 사람 확인</span>' : ok ? '<span class="ok">✔ 통과</span>' : '<span class="bad">⚠ 주의</span>';
  return `<div class="card"><h4>${title}</h4><table class="checks">${rows.map((r) => `<tr><td style="width:34%">${esc(r.check)}</td><td style="width:16%">${mark(r.ok)}</td><td>${esc(r.detail)}</td></tr>`).join("")}</table></div>`;
}

// ── 업무 자동화 에이전트 (12주차 3교시) ──
$("#agent-sample").onclick = async () => { $("#agent-text").value = await (await fetch("/static/sample_meeting.txt")).text(); };
$("#agent-run").onclick = (e) => busy(e.target, async () => {
  const r = await api("/api/agent/run", { method: "POST", body: JSON.stringify({ goal: $("#agent-goal").value, text: $("#agent-text").value }) });
  const steps = `<div class="card"><h4>🧭 작업 분해와 실행 (${esc(r.plan_method)} · ${r.latency}초)</h4>${r.steps.map((s, i) => `<div class="step"><span class="n">${i + 1}</span>
    <div><b>${esc(s.name)}</b> <code>${esc(s.tool)}</code> — ${s.status === "완료" ? "✅" : "❌"} ${esc(s.output)} <span class="muted">${s.sec}초</span><br><span class="muted">${esc(s.why)}</span></div></div>`).join("")}</div>`;
  const mail = r.email_draft ? `<div class="card"><h4>✉️ 후속 메일 초안 (발송하지 않음 — 확인 후 직접 보내세요)</h4><textarea rows="8" readonly>${esc(r.email_draft)}</textarea></div>` : "";
  const todos = (r.todos || []).map((t) => ({ ...t, reason: t.check }));
  renderCandidates($("#agent-result"), todos, steps + checksHtml("🛡️ 안전 점검", r.safety || []) + mail);
});

// ── 콘텐츠 생성 (13주차) ──
function contentHtml(r) {
  const d = r.data;
  if (r.kind === "blog") return `<div class="card"><h4>📰 ${esc(d.title)}</h4><p>${esc(d.intro)}</p>${(d.sections || []).map((s) => `<b>${esc(s.heading)}</b><p>${esc(s.body)}</p>`).join("")}<p>${esc(d.closing)}</p><div class="muted">${(d.hashtags || []).map(esc).join(" ")}</div></div>`;
  if (r.kind === "promo") return `<div class="card"><h4>📣 채널별 홍보 문구</h4>${(d.variants || []).map((v) => `<div class="hit"><b>${esc(v.channel)}</b> ${esc(v.text || "")}${v.headline ? `<b>${esc(v.headline)}</b> · ${esc(v.sub)}` : ""}</div>`).join("")}</div>`;
  if (r.kind === "script") return `<div class="card"><h4>🎬 ${esc(d.title)}</h4><table class="checks">${(d.scenes || []).map((s) => `<tr><td>#${s.no} · ${s.seconds}초</td><td>${esc(s.visual)}</td><td><b>${esc(s.narration)}</b><br><span class="muted">자막: ${esc(s.caption)}</span></td></tr>`).join("")}</table></div>`;
  if (r.kind === "detail") return `<div class="card"><h4>🛍️ ${esc(d.one_line)}</h4><ol>${(d.benefits || []).map((b) => `<li>${esc(b)}</li>`).join("")}</ol><p>${esc(d.detail)}</p><b>사용 전 확인할 점</b><ul>${(d.before_use || []).map((b) => `<li>${esc(b)}</li>`).join("")}</ul></div>`
    + (r.fixes?.length ? `<div class="card"><h4>✏️ 근거 없는 문장 → 자동 수정 (${r.fixes.length}개)</h4><table class="checks">${r.fixes.map((f) => `<tr><td><s>${esc(f.before)}</s></td><td>${esc(f.why)}</td><td>${esc(f.after_check)}</td></tr>`).join("")}</table></div>` : `<div class="card muted">근거 대조: 모든 문장에 근거가 있어 수정하지 않았습니다.</div>`);
  return `<div class="card"><h4>🖼️ 썸네일 프롬프트 개선 (글자: "${esc(d.headline_text)}" — 나중에 사람이 편집)</h4>${(d.versions || []).map((v) => `<div class="hit"><b>${esc(v.version)}</b> <span class="tag">+ ${esc(v.added)}</span><br>${esc(v.prompt_ko)}<br><span class="muted">${esc(v.prompt_en)}</span></div>`).join("")}</div>`;
}
$("#ct-run").onclick = (e) => busy(e.target, async () => {
  const body = { kind: $("#ct-kind").value, source: $("#ct-source").value, audience: $("#ct-audience").value,
    purpose: $("#ct-purpose").value, tone: $("#ct-tone").value, length: +$("#ct-length").value };
  const r = await api("/api/content", { method: "POST", body: JSON.stringify(body) });
  $("#ct-result").innerHTML = `<div class="muted">${esc(r.label)} · 근거: ${r.source === "week" ? "이번 주 완료한 일" : "서비스 소개 자료"} · ${r.latency}초</div>` + contentHtml(r) + checksHtml("✅ 자동 점검", r.checks);
});
$("#ct-kind").onchange = () => { $("#ct-length").value = $("#ct-kind").value === "script" ? 60 : 600; };

// ── 14주차: 조건 기반 할 일 추천 · 사용자 후기 분석 ──
const list = (v) => v.split(",").map((x) => x.trim()).filter(Boolean);
$("#rc-run").onclick = (e) => busy(e.target, async () => {
  const days = $("#rc-days").value;
  const body = { minutes: +$("#rc-min").value || null, purpose: $("#rc-purpose").value || null, due_within_days: days === "" ? null : +days,
    prefer: list($("#rc-prefer").value), exclude: list($("#rc-exclude").value), question: $("#rc-q").value };
  const r = await api("/api/recommend", { method: "POST", body: JSON.stringify(body) });
  if (r.status === "need_more_info") { $("#rc-result").innerHTML = `<div class="card">🙋 ${esc(r.question)}</div>`; return; }
  const ex = `<h4>제외한 할 일과 이유</h4><table class="checks">${(r.excluded || []).map((x) => `<tr><td>${esc(x.title)}</td><td>${esc(x.reason)}</td><td class="muted">${x.by === "코드" ? "코드 필터" : "AI 판단"}</td></tr>`).join("")}</table>`;
  if (r.status === "no_match") { $("#rc-result").innerHTML = `<div class="card">⚠️ ${esc(r.message)}${ex}</div>`; return; }
  $("#rc-result").innerHTML = `<div class="card"><h4>추천 ${r.recommendations.length}개 (후보 ${r.candidates}개 · ${r.latency}초)</h4>${r.recommendations.map((x) => `<div class="hit"><b>${esc(x.title)}</b> <span class="tag">${(x.matched || []).map(esc).join(" · ")}</span><br>${esc(x.reason)}</div>`).join("")}
    ${r.answer_to_question ? `<p>💬 ${esc(r.answer_to_question)}</p>` : ""}${ex}<h4>확인할 점</h4><ul>${(r.check_before || []).map((c) => `<li>${esc(c)}</li>`).join("")}</ul></div>` + checksHtml("✅ 추천 결과 점검", r.checks);
});
$("#rv-run").onclick = (e) => busy(e.target, async () => {
  const r = await api("/api/reviews/analyze", { method: "POST" });
  const a = r.analysis;
  const items = (xs) => (xs || []).map((x) => `<li>${esc(x.text || x.issue)} <span class="muted">후기 ${(x.review_ids || []).join(", ")}</span></li>`).join("");
  const sent = `<table class="checks"><tr><td>후기</td><td>사람</td><td>규칙(수업)</td><td>규칙(보완)</td><td>AI</td></tr>${r.sentiment_table.map((s) => `<tr><td>#${s.id}</td><td>${s.gold}</td><td>${s.rule_lecture}</td><td>${s.rule}</td><td>${esc(s.llm)}</td></tr>`).join("")}</table>`;
  const head = `<div class="card"><h4>📝 ${esc(a.page_summary)}</h4><div class="muted">${esc(a.overall)} · ${r.latency}초</div>
    <h4>장점</h4><ul>${items(a.pros)}</ul><h4>단점</h4><ul>${items(a.cons)}</ul><h4>반복 이슈</h4><ul>${items(a.repeated_issues)}</ul>
    <div class="muted">${esc(a.caution)}</div><h4>감성 분류 비교</h4>${sent}</div>` + checksHtml("✅ 후기 분석 점검", r.checks);
  renderCandidates($("#rv-result"), r.todos, head);
});

// ── 브리핑 ──
$("#brief-run").onclick = (e) => busy(e.target, async () => {
  const r = await api("/api/ai/briefing"); const b = $("#brief"); b.innerHTML = md(r.briefing); b.classList.remove("hidden");
});

// ── 탭 & 초기화 ──
document.querySelectorAll(".tabs button").forEach((b) => b.onclick = () => {
  document.querySelectorAll(".tabs button, .tab").forEach((x) => x.classList.remove("active"));
  b.classList.add("active"); $(`#tab-${b.dataset.tab}`).classList.add("active");
});
api("/health").then((h) => $("#health").textContent = `🟢 ${h.model} · 프롬프트 ${h.prompt_version.toUpperCase()}`).catch(() => $("#health").textContent = "🔴 서버 연결 실패");
loadTodos(); loadDocs();
