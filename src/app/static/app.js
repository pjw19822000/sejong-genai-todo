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
    <div class="muted">${r.latency}초</div></div>`;
  renderCandidates($("#meeting-result"), r.action_items, head);
});

// ── 문서 RAG ──
async function loadDocs() {
  const docs = await api("/api/docs");
  $("#doc-list").innerHTML = docs.map((d) => `<li>${esc(d.doc_name)} <span class="muted">(${d.chunks}개 조각)</span></li>`).join("") || `<li class="muted">업로드된 문서 없음</li>`;
}
$("#doc-upload").onclick = (e) => busy(e.target, async () => {
  const f = $("#doc-file").files[0]; if (!f) throw new Error("파일을 선택하세요");
  const fd = new FormData(); fd.append("file", f);
  const r = await api("/api/docs", { method: "POST", body: fd });
  toast(`${r.doc_name}: ${r.chunks}개 조각 저장`); loadDocs();
});
const hitsHtml = (hits) => hits.length ? `<details><summary class="muted">검색된 근거 ${hits.length}개 보기</summary>${hits.map((h, i) => `<div class="hit">[${i + 1}] ${esc(h.doc_name)} p.${h.page} · 유사도 ${h.score}<br>${esc(h.text.slice(0, 160))}…</div>`).join("")}</details>` : "";
$("#doc-extract").onclick = (e) => busy(e.target, async () => {
  const r = await api("/api/docs/extract", { method: "POST", body: JSON.stringify({ top_k: +$("#doc-k").value }) });
  renderCandidates($("#doc-result"), r.tasks, `<div class="muted">${r.latency ?? "-"}초</div>${hitsHtml(r.hits)}`);
});
$("#doc-ask").onclick = (e) => busy(e.target, async () => {
  const r = await api("/api/docs/ask", { method: "POST", body: JSON.stringify({ question: $("#doc-q").value, top_k: +$("#doc-k").value }) });
  $("#doc-result").innerHTML = `<div class="card"><h4>💬 답변</h4>${esc(r.answer)}<div class="muted">${r.latency}초</div>${hitsHtml(r.hits)}</div>`;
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
