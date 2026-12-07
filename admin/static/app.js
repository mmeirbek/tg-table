"use strict";

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
const WEEKDAYS = ["Понедельник", "Вторник", "Среда", "Четверг", "Пятница", "Суббота", "Воскресенье"];
const STATUS_RU = { pending: "в очереди", sent: "отправлено", failed: "ошибка", blocked: "заблокирован", skipped: "пропущено" };
const DIRS = { classes: "Классы", teachers: "Учителя", subjects: "Предметы", rooms: "Кабинеты" };
let dirCache = { classes: [], teachers: [], subjects: [], rooms: [] };
let importFile = null;

function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function toast(text, bad = false) {
  const el = $("#toast");
  el.textContent = text;
  el.className = "toast" + (bad ? " bad" : "");
  el.hidden = false;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => (el.hidden = true), bad ? 7000 : 3500);
}

async function api(method, path, body) {
  const opts = { method, headers: { "X-TGTable": "1" }, credentials: "same-origin" };
  if (body instanceof FormData) opts.body = body;
  else if (body !== undefined) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  const res = await fetch(path, opts);
  if (res.status === 401 && path !== "/api/login") {
    showLogin();
    throw new Error("Сессия истекла, войдите снова");
  }
  const data = res.headers.get("content-type")?.includes("json") ? await res.json() : null;
  if (!res.ok) throw new Error(data?.detail || `Ошибка ${res.status}`);
  return data;
}

async function run(action, successText) {
  try {
    const result = await action();
    if (successText) toast(successText);
    return result;
  } catch (err) {
    toast(err.message, true);
    return undefined;
  }
}

// --- dates -------------------------------------------------------------------

const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const parseIso = (s) => { const [y, m, d] = s.split("-").map(Number); return new Date(y, m - 1, d); };
const addDays = (s, n) => { const d = parseIso(s); d.setDate(d.getDate() + n); return iso(d); };
const monday = (s) => { const d = parseIso(s); const wd = (d.getDay() + 6) % 7; d.setDate(d.getDate() - wd); return iso(d); };
let today = iso(new Date());
const ruDate = (s) => { const d = parseIso(s); return `${WEEKDAYS[(d.getDay() + 6) % 7]}, ${s.split("-").reverse().join(".")}`; };

// --- auth & navigation --------------------------------------------------------

function showLogin() {
  $("#app-view").hidden = true;
  $("#login-view").hidden = false;
}

async function showApp() {
  $("#login-view").hidden = true;
  $("#app-view").hidden = false;
  await loadDirs();
  openTab("overview");
}

$("#login-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const form = new FormData(e.target);
  try {
    await api("POST", "/api/login", { username: form.get("username"), password: form.get("password") });
    $("#login-error").hidden = true;
    await showApp();
  } catch (err) {
    $("#login-error").textContent = err.message;
    $("#login-error").hidden = false;
  }
});

$("#logout").addEventListener("click", async () => {
  await api("POST", "/api/logout");
  showLogin();
});

const loaders = {};
function openTab(name) {
  $$("#tabs button").forEach((b) => b.classList.toggle("active", b.dataset.tab === name));
  $$("[data-panel]").forEach((p) => (p.hidden = p.dataset.panel !== name));
  if (loaders[name]) run(loaders[name]);
}
$("#tabs").addEventListener("click", (e) => { if (e.target.dataset.tab) openTab(e.target.dataset.tab); });

// --- directories --------------------------------------------------------------

async function loadDirs() {
  for (const kind of Object.keys(DIRS)) dirCache[kind] = await api("GET", `/api/dir/${kind}`);
  $$("select[data-dir]").forEach(fillDirSelect);
  fillDirSelect($("#sch-class"), "classes");
  fillDirSelect($("#repl-class"), "classes");
}

function fillDirSelect(select, kindOverride) {
  const kind = typeof kindOverride === "string" ? kindOverride : select.dataset.dir;
  const keep = select.value;
  const empty = select.dataset.empty;
  select.innerHTML = (empty !== undefined ? `<option value="">${esc(empty)}</option>` : "") +
    dirCache[kind].map((i) => `<option value="${i.id}">${esc(i.name)}</option>`).join("");
  if ([...select.options].some((o) => o.value === keep)) select.value = keep;
}

loaders.directory = async () => {
  await loadDirs();
  $("#dirs").innerHTML = Object.entries(DIRS).map(([kind, title]) => `
    <div class="card">
      <h3>${title} <span class="muted">(${dirCache[kind].length})</span></h3>
      <ul class="dir-list">${dirCache[kind].map((i) => `
        <li><span>${esc(i.name)}</span>
          <span class="row-actions">
            <button data-rename="${kind}:${i.id}" data-name="${esc(i.name)}">Изменить</button>
            <button class="danger" data-delete="${kind}:${i.id}" data-name="${esc(i.name)}">Удалить</button>
          </span></li>`).join("") || '<li class="muted">Пусто</li>'}
      </ul>
      <form class="dir-add" data-add="${kind}"><input placeholder="Добавить…" required maxlength="128"><button class="primary">+</button></form>
    </div>`).join("");
  await loadBells();
};

$("#dirs").addEventListener("submit", async (e) => {
  e.preventDefault();
  const kind = e.target.dataset.add;
  const input = $("input", e.target);
  if (await run(() => api("POST", `/api/dir/${kind}`, { name: input.value }), "Добавлено") !== undefined) loaders.directory();
});

$("#dirs").addEventListener("click", async (e) => {
  const btn = e.target.closest("button");
  if (!btn) return;
  if (btn.dataset.rename) {
    const [kind, id] = btn.dataset.rename.split(":");
    const name = prompt("Новое название", btn.dataset.name);
    if (name && (await run(() => api("PUT", `/api/dir/${kind}/${id}`, { name }), "Сохранено")) !== undefined) loaders.directory();
  } else if (btn.dataset.delete) {
    const [kind, id] = btn.dataset.delete.split(":");
    const extra = kind === "classes" ? "\nВсе уроки и замены этого класса тоже будут удалены." : "";
    if (confirm(`Удалить «${btn.dataset.name}»?${extra}`) &&
        (await run(() => api("DELETE", `/api/dir/${kind}/${id}`), "Удалено")) !== undefined) loaders.directory();
  }
});

function bellRow(b = { lesson_number: "", start_time: "", end_time: "" }) {
  return `<tr><td><input type="number" min="1" max="20" value="${b.lesson_number}" class="b-num"></td>
    <td><input type="time" value="${b.start_time}" class="b-start"></td>
    <td><input type="time" value="${b.end_time}" class="b-end"></td>
    <td><button class="danger b-del">✕</button></td></tr>`;
}

async function loadBells() {
  const bells = await api("GET", "/api/bells");
  $("#bells-table").innerHTML = "<tr><th>№</th><th>Начало</th><th>Конец</th><th></th></tr>" + bells.map(bellRow).join("");
}
$("#bell-add").addEventListener("click", () => $("#bells-table").insertAdjacentHTML("beforeend", bellRow()));
$("#bells-table").addEventListener("click", (e) => { if (e.target.classList.contains("b-del")) e.target.closest("tr").remove(); });
$("#bell-save").addEventListener("click", async () => {
  const bells = $$("#bells-table tr").slice(1).map((tr) => ({
    lesson_number: Number($(".b-num", tr).value), start_time: $(".b-start", tr).value, end_time: $(".b-end", tr).value,
  })).filter((b) => b.lesson_number || b.start_time || b.end_time);
  if ((await run(() => api("PUT", "/api/bells", { bells }), "Звонки сохранены")) !== undefined) loadBells();
});

// --- overview -----------------------------------------------------------------

loaders.overview = async () => {
  const o = await api("GET", "/api/overview");
  today = o.today;
  const n = o.notifications;
  $("#overview").innerHTML = `
    <div class="card"><div class="muted">Сегодня (${esc(o.timezone)})</div><div class="stat">${o.today.split("-").reverse().join(".")}</div>
      <div class="${o.bot_running ? "" : "error"}">${o.bot_running ? "Бот работает" : "Бот не запущен"}</div></div>
    <div class="card"><div class="muted">Пользователи</div><div class="stat">${o.users.total}</div>
      <div class="muted">учеников ${o.users.by_role.student || 0} · учителей ${o.users.by_role.teacher || 0} · не завершили ${o.users.by_role.unregistered || 0}</div></div>
    <div class="card"><div class="muted">Справочники</div><div>Классов ${o.counts.classes} · учителей ${o.counts.teachers}</div>
      <div>Предметов ${o.counts.subjects} · кабинетов ${o.counts.rooms}</div></div>
    <div class="card"><div class="muted">Предстоящие</div><div>Уроков ${o.counts.lessons_upcoming}</div><div>Активных замен ${o.counts.replacements_active}</div></div>
    <div class="card"><div class="muted">Уведомления</div><div>Отправлено ${n.sent} · в очереди ${n.pending}</div>
      <div class="${n.failed + n.blocked ? "error" : ""}">Ошибок ${n.failed} · заблокировали ${n.blocked} · пропущено ${n.skipped}</div></div>`;
};

// --- schedule -----------------------------------------------------------------

$("#sch-week").value = monday(today);
loaders.schedule = async () => {
  if (!dirCache.classes.length) await loadDirs();
  const classId = $("#sch-class").value;
  const days = $("#sch-days");
  if (!classId) { days.innerHTML = '<p class="muted">Сначала добавьте класс в «Справочниках» или импортируйте расписание.</p>'; return; }
  const from = monday($("#sch-week").value || today);
  $("#sch-week").value = from;
  const lessons = await api("GET", `/api/lessons?class_id=${classId}&from=${from}&to=${addDays(from, 6)}`);
  const html = [];
  for (let i = 0; i < 7; i++) {
    const day = addDays(from, i);
    const list = lessons.filter((l) => l.date === day);
    if (i === 6 && !list.length) continue;
    html.push(`<div class="day"><h3>${ruDate(day)}</h3>${list.length ? `<div class="table-wrap"><table>
      <tr><th>№</th><th>Время</th><th>Предмет</th><th>Учитель</th><th>Кабинет</th><th>ДЗ</th><th></th></tr>
      ${list.map((l) => `<tr><td>${l.lesson_number}</td><td class="nowrap">${l.start_time}–${l.end_time}</td>
        <td>${esc(l.subject)}</td><td>${esc(l.teacher || "—")}</td><td>${esc(l.room || "—")}</td><td>${esc(l.homework || "")}</td>
        <td><span class="row-actions"><button data-edit="${l.id}">Изменить</button><button class="danger" data-del="${l.id}">Удалить</button></span></td></tr>`).join("")}
      </table></div>` : '<p class="muted">Уроков нет</p>'}</div>`);
  }
  days.innerHTML = html.join("");
  days.lessons = lessons;
};
$("#sch-class").addEventListener("change", () => run(loaders.schedule));
$("#sch-week").addEventListener("change", () => run(loaders.schedule));
$("#sch-prev").addEventListener("click", () => { $("#sch-week").value = addDays(monday($("#sch-week").value), -7); run(loaders.schedule); });
$("#sch-next").addEventListener("click", () => { $("#sch-week").value = addDays(monday($("#sch-week").value), 7); run(loaders.schedule); });

function openLesson(lesson) {
  const form = $("#lesson-form");
  form.reset();
  $$("select[data-dir]", form).forEach(fillDirSelect);
  $("#lesson-title").textContent = lesson?.id ? "Изменить урок" : "Новый урок";
  const values = lesson || { class_id: $("#sch-class").value, date: monday($("#sch-week").value) };
  for (const [k, v] of Object.entries(values)) if (form.elements[k]) form.elements[k].value = v ?? "";
  $("#lesson-dialog").showModal();
}
$("#sch-add").addEventListener("click", () => openLesson(null));
$("#lesson-cancel").addEventListener("click", () => $("#lesson-dialog").close());
$("#sch-days").addEventListener("click", async (e) => {
  const btn = e.target.closest("button");
  if (!btn) return;
  if (btn.dataset.edit) openLesson($("#sch-days").lessons.find((l) => l.id === Number(btn.dataset.edit)));
  if (btn.dataset.del && confirm("Удалить урок?") &&
      (await run(() => api("DELETE", `/api/lessons/${btn.dataset.del}`), "Урок удалён")) !== undefined) run(loaders.schedule);
});
$("#lesson-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = e.target.elements;
  const num = (v) => (v === "" ? null : Number(v));
  const body = {
    class_id: Number(f.class_id.value), date: f.date.value, lesson_number: Number(f.lesson_number.value),
    start_time: f.start_time.value || null, end_time: f.end_time.value || null,
    subject_id: Number(f.subject_id.value), teacher_id: num(f.teacher_id.value), room_id: num(f.room_id.value),
    homework: f.homework.value || null,
  };
  const id = f.id.value;
  const ok = await run(() => api(id ? "PUT" : "POST", id ? `/api/lessons/${id}` : "/api/lessons", body), "Урок сохранён");
  if (ok !== undefined) { $("#lesson-dialog").close(); run(loaders.schedule); }
});
$("#sch-copy").addEventListener("click", async () => {
  const from = monday($("#sch-week").value);
  const to = addDays(from, 7);
  if (!confirm(`Скопировать уроки всех классов с недели ${from} на неделю ${to}? Домашние задания не копируются.`)) return;
  const send = (overwrite) => api("POST", "/api/lessons/copy-week", { source_monday: from, target_monday: to, overwrite });
  try {
    const r = await send(false);
    toast(`Скопировано уроков: ${r.copied}`);
  } catch (err) {
    if (!/overwrite/.test(err.message)) return toast(err.message, true);
    if (!confirm("На следующей неделе уже есть уроки. Заменить их?")) return;
    const r = await run(() => send(true));
    if (r) toast(`Скопировано уроков: ${r.copied}`);
  }
});

// --- replacements ---------------------------------------------------------------

$("#repl-date").value = today;
$("#repl-from").value = addDays(today, -30);
$("#repl-to").value = addDays(today, 30);

async function loadReplLessons() {
  const classId = $("#repl-class").value, day = $("#repl-date").value;
  const sel = $("#repl-lesson");
  if (!classId || !day) { sel.innerHTML = ""; return; }
  const lessons = await api("GET", `/api/lessons?class_id=${classId}&from=${day}&to=${day}`);
  sel.innerHTML = lessons.length
    ? lessons.map((l) => `<option value="${l.lesson_number}">${l.lesson_number}. ${l.start_time} ${esc(l.subject)} — ${esc(l.teacher || "")}</option>`).join("")
    : '<option value="">Нет уроков в этот день</option>';
}
$("#repl-class").addEventListener("change", () => run(loadReplLessons));
$("#repl-date").addEventListener("change", () => run(loadReplLessons));
$("#repl-status").addEventListener("change", (e) => $$(".repl-new").forEach((el) => (el.hidden = e.target.value === "cancelled")));

$("#repl-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = e.target.elements;
  const num = (v) => (v === "" ? null : Number(v));
  if (!f.lesson_number.value) return toast("Выберите урок", true);
  const body = {
    class_id: Number(f.class_id.value), date: f.date.value, lesson_number: Number(f.lesson_number.value), status: f.status.value,
    new_subject_id: num(f.new_subject_id.value), new_teacher_id: num(f.new_teacher_id.value), new_room_id: num(f.new_room_id.value),
    reason: f.reason.value || null,
  };
  const r = await run(() => api("POST", "/api/replacements", body));
  if (r) { toast(r.created ? "Замена сохранена, уведомления отправляются" : "Такая замена уже есть"); f.reason.value = ""; run(loaders.replacements); }
});

loaders.replacements = async () => {
  if (!dirCache.classes.length) await loadDirs();
  await loadReplLessons();
  const q = `from=${$("#repl-from").value}&to=${$("#repl-to").value}&include_revoked=${$("#repl-revoked").checked}`;
  const items = await api("GET", `/api/replacements?${q}`);
  const change = (r) => r.status === "cancelled" ? "урок отменён" :
    [r.new_subject !== r.old_subject && r.new_subject, r.new_teacher !== r.old_teacher && r.new_teacher, r.new_room !== r.old_room && r.new_room && `каб. ${r.new_room}`]
      .filter(Boolean).map(esc).join(", ");
  const notif = (n) => Object.entries(n).map(([s, c]) => `<span class="tag ${s}">${STATUS_RU[s] || s}: ${c}</span>`).join(" ") || '<span class="muted">—</span>';
  $("#repl-table").innerHTML = "<tr><th>Дата</th><th>Класс</th><th>Урок</th><th>Было</th><th>Стало</th><th>Причина</th><th>Уведомления</th><th></th></tr>" +
    (items.map((r) => `<tr class="${r.revoked_at ? "revoked" : ""}">
      <td class="nowrap">${r.date.split("-").reverse().join(".")}</td><td>${esc(r.class_name)}</td><td>${r.lesson_number}</td>
      <td>${esc([r.old_subject, r.old_teacher, r.old_room && "каб. " + r.old_room].filter(Boolean).join(", "))}</td>
      <td><span class="tag ${r.status}">${r.status === "replaced" ? "замена" : "отмена"}</span> ${change(r)}</td>
      <td>${esc(r.reason || "")}</td><td>${notif(r.notifications)}</td>
      <td>${r.revoked_at ? '<span class="muted">отозвана</span>' : `<button class="danger" data-revoke="${r.id}">Отозвать</button>`}</td></tr>`).join("") ||
      '<tr><td colspan="8" class="muted">Замен нет</td></tr>');
};
$("#repl-refresh").addEventListener("click", () => run(loaders.replacements));
$("#repl-revoked").addEventListener("change", () => run(loaders.replacements));
$("#repl-table").addEventListener("click", async (e) => {
  const id = e.target.dataset?.revoke;
  if (id && confirm("Отозвать замену? Ученики и учителя получат уведомление, что урок пройдёт по расписанию.") &&
      (await run(() => api("POST", `/api/replacements/${id}/revoke`), "Замена отозвана")) !== undefined) run(loaders.replacements);
});

// --- import -----------------------------------------------------------------------

function renderReport(r, imported) {
  const list = (items, cls) => items.length ? `<ul class="${cls}">${items.map((i) => `<li>${esc(i)}</li>`).join("")}</ul>` : "";
  let head;
  if (imported) {
    const c = r.result;
    head = `<p><strong>Импорт выполнен.</strong> Уроков сохранено: ${c.lessons_saved}, удалено: ${c.lessons_removed};
      замен создано: ${c.replacements_created}, без изменений: ${c.replacements_unchanged}; звонков: ${c.bells}.</p>`;
  } else if (r.valid) {
    const s = r.summary;
    const created = Object.entries(s.new || {}).filter(([, n]) => n).map(([k, n]) => `${DIRS[k].toLowerCase()}: ${n}`).join(", ");
    head = `<p><strong>Файл корректен.</strong> Дней: ${s.days}, классов: ${s.classes.length} (${esc(s.classes.join(", "))}),
      уроков: ${s.lessons}, замен: ${s.replacements}${created ? `, будет создано — ${created}` : ""}.</p>`;
  } else {
    head = `<p class="error"><strong>Найдено ошибок: ${r.errors.length}.</strong> Ничего не сохранено. Исправьте файл и проверьте снова.</p>`;
  }
  $("#imp-report").innerHTML = `<div class="report">${head}${list(r.errors, "errors")}${r.warnings.length ? "<p>Предупреждения:</p>" : ""}${list(r.warnings, "warnings")}</div>`;
}

$("#imp-file").addEventListener("change", (e) => { importFile = e.target.files[0] || null; $("#imp-run").disabled = true; $("#imp-report").innerHTML = ""; });
$("#imp-check").addEventListener("click", async () => {
  if (!importFile) return toast("Выберите JSON-файл", true);
  const fd = new FormData();
  fd.append("file", importFile);
  const r = await run(() => api("POST", "/api/import/validate", fd));
  if (r) { renderReport(r, false); $("#imp-run").disabled = !r.valid; }
});
$("#imp-run").addEventListener("click", async () => {
  const fd = new FormData();
  fd.append("file", importFile);
  fd.append("notify", $("#imp-notify").checked ? "true" : "false");
  const r = await run(() => api("POST", "/api/import", fd));
  if (r) { renderReport(r, r.imported); $("#imp-run").disabled = true; await loadDirs(); }
});

// --- export -----------------------------------------------------------------------

$("#exp-from").value = monday(today);
$("#exp-to").value = addDays(monday(today), 6);
function updateExportLink() {
  const cls = $("#exp-class").value;
  $("#exp-link").href = `/api/export?from=${$("#exp-from").value}&to=${$("#exp-to").value}${cls ? `&class_id=${cls}` : ""}`;
}
["#exp-from", "#exp-to", "#exp-class"].forEach((s) => $(s).addEventListener("change", updateExportLink));
loaders.export = async () => updateExportLink();

// --- notifications ------------------------------------------------------------------

loaders.notifications = async () => {
  const st = $("#ntf-status").value;
  const rows = await api("GET", `/api/notifications${st ? `?status=${st}` : ""}`);
  $("#ntf-table").innerHTML = "<tr><th>Создано</th><th>Тип</th><th>Получатель</th><th>Статус</th><th>Попыток</th><th>Отправлено</th><th>Ошибка</th></tr>" +
    (rows.map((n) => `<tr title="${esc(n.text.replace(/<[^>]+>/g, ""))}">
      <td class="nowrap">${n.created_at.replace("T", " ").slice(0, 16)}</td>
      <td>${n.kind === "reminder" ? "напоминание" : `замена #${n.replacement_id ?? "—"}`}</td>
      <td>${esc(n.user)} <span class="muted">${n.user_role === "teacher" ? "учитель" : "ученик"}</span></td>
      <td><span class="tag ${n.status}">${STATUS_RU[n.status]}</span></td><td>${n.attempts}</td>
      <td class="nowrap">${n.sent_at ? n.sent_at.replace("T", " ").slice(0, 16) : ""}</td><td>${esc(n.error || "")}</td></tr>`).join("") ||
      '<tr><td colspan="7" class="muted">Пока нет уведомлений</td></tr>');
};
$("#ntf-status").addEventListener("change", () => run(loaders.notifications));
$("#ntf-refresh").addEventListener("click", () => run(loaders.notifications));
$("#ntf-retry").addEventListener("click", async () => {
  const r = await run(() => api("POST", "/api/notifications/retry-failed"));
  if (r) { toast(`Повторно поставлено в очередь: ${r.requeued}`); run(loaders.notifications); }
});

// --- start ----------------------------------------------------------------------------

(async () => {
  const me = await api("GET", "/api/me").catch(() => ({ signed_in: false }));
  if (me.signed_in) await run(showApp);
  else showLogin();
})();
