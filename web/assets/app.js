/* ledian 前端逻辑 · 原生 ES 模块，无构建步骤。
   接口约定见 docs/frontend-spec.md 与 README 的 API 表。 */

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

const STATUS_TEXT = { candidate: "候选池", qualified: "新入围", saved: "已入库" };

const REASON_TEXT = {
  official: "官方一手来源确认，变化影响明确",
  independent: "两个独立来源佐证同一变化",
  rising: "同平台连续上榜且名次明显上升",
};

const SOURCE_STATE = {
  pending: "查询中",
  running: "查询中",
  ok: "已返回",
  empty: "无结果",
  blocked: "被拦截",
  timeout: "超时",
  error: "失败",
  unsupported: "未接入",
  done: "已完成",
};

const SOURCE_STATE_NOTE = {
  blocked: "平台要求登录态，未配置 Cookie",
  timeout: "请求超时，稍后重试",
  error: "接口不可用或页面结构变化",
  unsupported: "该来源暂未提供免费搜索",
  empty: "没有匹配的榜外内容",
};

function el(tag, cls, text) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text !== undefined) node.textContent = text;
  return node;
}

function icon(paths, size = 16, stroke = "currentColor") {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("width", size);
  svg.setAttribute("height", size);
  svg.setAttribute("fill", "none");
  svg.setAttribute("stroke", stroke);
  svg.setAttribute("stroke-width", "1.6");
  svg.setAttribute("stroke-linecap", "round");
  svg.setAttribute("stroke-linejoin", "round");
  for (const d of paths) {
    const p = document.createElementNS("http://www.w3.org/2000/svg", "path");
    p.setAttribute("d", d);
    svg.appendChild(p);
  }
  return svg;
}

/* ---------- 接口 ---------- */

class Unauthorized extends Error {}

async function api(path, options = {}) {
  const init = { credentials: "same-origin", ...options };
  if (init.body !== undefined && typeof init.body !== "string") {
    init.headers = { "Content-Type": "application/json", ...(init.headers || {}) };
    init.body = JSON.stringify(init.body);
  }
  const res = await fetch(path, init);
  if (res.status === 401) throw new Unauthorized("请先登录");
  let data = {};
  try {
    data = await res.json();
  } catch {
    data = {};
  }
  if (!res.ok) throw new Error(data.error || `请求失败（${res.status}）`);
  return data;
}

function gotoLogin() {
  const next = encodeURIComponent(location.pathname + location.search);
  location.replace(`/login?next=${next}`);
}

/* ---------- 时间 ---------- */

function relTime(seconds) {
  if (!seconds) return "未知时间";
  const diff = Math.max(0, Math.floor(Date.now() / 1000) - seconds);
  if (diff < 60) return "刚刚";
  if (diff < 3600) return `${Math.floor(diff / 60)} 分钟前`;
  if (diff < 86400) return `${Math.floor(diff / 3600)} 小时前`;
  if (diff < 7 * 86400) return `${Math.floor(diff / 86400)} 天前`;
  const d = new Date(seconds * 1000);
  return `${d.getMonth() + 1} 月 ${d.getDate()} 日`;
}

function absTime(seconds) {
  if (!seconds) return "";
  const d = new Date(seconds * 1000);
  const p = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

function hoursLeft(seconds) {
  const left = Math.max(0, seconds - Math.floor(Date.now() / 1000));
  const h = Math.ceil(left / 3600);
  return h <= 0 ? "追踪结束" : `追踪中 · 剩 ${h} 小时`;
}

/* ---------- 提示 ---------- */

let toastWrap = null;

function toast(message, kind = "info", ms = 3200) {
  if (!toastWrap) {
    toastWrap = el("div", "toast-wrap");
    document.body.appendChild(toastWrap);
  }
  const node = el("div", "toast", message);
  node.dataset.kind = kind;
  toastWrap.appendChild(node);
  setTimeout(() => node.remove(), ms);
}

/* ---------- 卡片 ---------- */

function stateTag(card) {
  if (card.pushed_at) return el("span", "tag tag-saved", STATUS_TEXT.saved);
  if (card.qualified_at) return el("span", "tag tag-qualified", STATUS_TEXT.qualified);
  return el("span", "tag tag-candidate", STATUS_TEXT.candidate);
}

function categoryTags(card) {
  const frag = document.createDocumentFragment();
  if (card.products && card.products.length) {
    frag.appendChild(el("span", "tag tag-product", card.products[0]));
  }
  if (card.industry && card.industry.length) {
    frag.appendChild(el("span", "tag tag-industry", "AI 行业"));
  }
  return frag;
}

function summaryOf(card) {
  const first = (card.sources || [])[0];
  const text = (first && (first.description || first.title)) || "";
  return text.length > 120 ? `${text.slice(0, 120)}…` : text;
}

function buildCard(card) {
  const node = el("article", "card");
  node.dataset.id = card.id;

  const head = el("div", "card-head");
  const main = el("div", "card-main");
  const title = el("h3", "card-title", card.title);
  main.appendChild(title);
  const summary = summaryOf(card);
  if (summary && summary !== card.title) main.appendChild(el("p", "card-summary", summary));
  head.appendChild(main);
  head.appendChild(stateTag(card));

  const meta = el("div", "card-meta");
  meta.appendChild(categoryTags(card));
  if (card.pushed_at) {
    const track = el("span", "tag tag-tracking");
    track.appendChild(el("span", "dot"));
    track.appendChild(el("span", "", hoursLeft(card.tracking_until)));
    if (card.tracking_status === "ended") {
      track.className = "tag tag-ended";
      track.textContent = "追踪结束";
    }
    meta.appendChild(track);
    meta.appendChild(el("span", "meta-sep"));
  }
  meta.appendChild(el("span", "", `${(card.sources || []).length} 个来源`));
  meta.appendChild(el("span", "meta-sep"));

  const time = el("span", "", relTime(card.last_seen));
  time.title = absTime(card.last_seen);
  meta.appendChild(time);

  const actions = el("div", "card-actions");
  const expand = el("button", "ghost-btn", "展开");
  expand.type = "button";
  expand.setAttribute("aria-expanded", "false");
  actions.appendChild(expand);

  const push = el("button", "push", card.pushed_by_me ? `已推 · ${card.push_count} 人` : "推");
  push.type = "button";
  if (card.pushed_by_me) {
    push.dataset.pushed = "1";
    push.disabled = true;
  }
  push.addEventListener("click", () => handlePush(card, push));
  actions.appendChild(push);
  meta.appendChild(actions);

  node.appendChild(head);
  node.appendChild(meta);

  expand.addEventListener("click", () => toggleDetail(node, card, expand));
  return node;
}

async function toggleDetail(node, card, button) {
  const open = node.dataset.open === "1";
  if (open) {
    node.dataset.open = "0";
    button.setAttribute("aria-expanded", "false");
    button.textContent = "展开";
    const detail = $(".card-detail", node);
    if (detail) detail.remove();
    return;
  }
  button.disabled = true;
  button.textContent = "加载中";
  try {
    const full = await api(`/api/events/${card.id}`);
    const detail = renderDetail(full || card);
    node.appendChild(detail);
    node.dataset.open = "1";
    button.setAttribute("aria-expanded", "true");
    button.textContent = "收起";
  } catch (err) {
    toast(err.message, "error");
    button.textContent = "展开";
  } finally {
    button.disabled = false;
  }
}

function renderDetail(card) {
  const wrap = el("div", "card-detail");

  const reason = card.qualification_reason || REASON_TEXT[card.qualification];
  if (reason) {
    const row = el("div", "detail-row");
    row.appendChild(el("span", "detail-key", "入围原因"));
    row.appendChild(el("span", "", reason));
    wrap.appendChild(row);
  }

  const count = el("div", "detail-row");
  count.appendChild(el("span", "detail-key", "推荐"));
  count.appendChild(el("span", "", `${card.push_count || 0} 人`));
  wrap.appendChild(count);

  if (card.pushed_at) {
    const track = el("div", "detail-row");
    track.appendChild(el("span", "detail-key", "追踪"));
    track.appendChild(
      el("span", "", card.tracking_status === "ended" ? "已结束（历史选题长期保留）" : hoursLeft(card.tracking_until)),
    );
    wrap.appendChild(track);
  }

  const listTitle = el("div", "detail-row");
  listTitle.appendChild(el("span", "detail-key", "全部来源"));
  listTitle.appendChild(el("span", "", `${(card.sources || []).length} 条`));
  wrap.appendChild(listTitle);

  const list = el("ul", "source-list");
  for (const src of card.sources || []) {
    const li = el("li");
    li.appendChild(el("span", "source-name", src.name || src.source_id));
    if (src.url) {
      const a = el("a", "source-link", src.title || src.url);
      a.href = src.url;
      a.target = "_blank";
      a.rel = "noopener noreferrer";
      li.appendChild(a);
    } else {
      li.appendChild(el("span", "source-dead", "原文已失效"));
    }
    const t = el("span", "source-time", relTime(src.first_seen));
    t.title = absTime(src.first_seen);
    li.appendChild(t);
    list.appendChild(li);
  }
  if (!list.children.length) list.appendChild(el("li", "source-dead", "该事件暂无可用来源"));
  wrap.appendChild(list);

  if (card.merged_from && card.merged_from.length) {
    const mergedRow = el("div", "detail-row");
    mergedRow.appendChild(el("span", "detail-key", "已关联"));
    mergedRow.appendChild(el("span", "", `${card.merged_from.length} 条`));
    wrap.appendChild(mergedRow);
    const merged = el("ul", "merge-list");
    for (const item of card.merged_from) {
      const li = el("li");
      li.appendChild(el("span", "merge-title", item.title));
      const undo = el("button", "ghost-btn", "撤销");
      undo.type = "button";
      undo.addEventListener("click", () => handleUnmerge(card, item, undo));
      li.appendChild(undo);
      merged.appendChild(li);
    }
    wrap.appendChild(merged);
  }

  const actions = el("div", "detail-actions");
  const share = el("button", "ghost-btn", "复制分享链接");
  share.type = "button";
  share.addEventListener("click", () => handleShare("event", card.id, share));
  actions.appendChild(share);
  wrap.appendChild(actions);

  return wrap;
}

async function handleUnmerge(card, merge, button) {
  if (!window.confirm(`撤销与「${merge.title}」的关联？撤销后它恢复为独立条目。`)) return;
  button.disabled = true;
  button.textContent = "撤销中";
  try {
    await api(`/api/events/${card.id}/unmerge`, { method: "POST", body: { merge_id: merge.merge_id } });
    toast("已撤销关联，条目恢复独立");
    await loadList(true);
  } catch (err) {
    button.disabled = false;
    button.textContent = "撤销";
    toast(err.message, "error");
  }
}

async function handleShare(kind, id, button) {
  const label = button.textContent;
  button.disabled = true;
  try {
    const route = kind === "event" ? `/api/events/${id}/share` : `/api/searches/${id}/share`;
    const data = await api(route, { method: "POST", body: {} });
    const url = new URL(data.path, location.origin).href;
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(url);
      toast("分享链接已复制");
    } else {
      window.prompt("复制以下分享链接", url);
    }
  } catch (err) {
    toast(err.message, "error");
  } finally {
    button.disabled = false;
    button.textContent = label;
  }
}

async function handlePush(card, button) {
  if (button.dataset.pushed === "1") return;
  button.disabled = true;
  const original = button.textContent;
  button.textContent = "提交中";
  try {
    const updated = await api(`/api/events/${card.id}/push`, { method: "POST", body: {} });
    card.pushed_at = updated.pushed_at;
    card.pushed_by_me = true;
    card.push_count = updated.push_count;
    card.tracking_until = updated.tracking_until;
    card.tracking_status = updated.tracking_status;
    button.dataset.pushed = "1";
    button.textContent = `已推 · ${updated.push_count} 人`;
    const tag = button.closest(".card").querySelector(".card-state .tag");
    if (tag) {
      tag.className = "tag tag-saved";
      tag.textContent = STATUS_TEXT.saved;
    }
    toast("已入库，开始 48 小时追踪");
  } catch (err) {
    button.disabled = false;
    button.textContent = original;
    toast(err.message, "error");
  }
}

/* ---------- 列表 ---------- */

const state = { items: [], nextOffset: null, loading: false };

function readFilters() {
  const params = new URLSearchParams(location.search);
  return {
    q: params.get("q") || "",
    category: params.get("category") || "all",
    source: params.get("source") || "",
    tracking: params.get("tracking") || "",
    days: params.get("days") || "",
    scope: params.get("scope") || document.body.dataset.scope || "recent",
  };
}

function writeFilters(patch) {
  const params = new URLSearchParams(location.search);
  for (const [key, value] of Object.entries(patch)) {
    if (value) params.set(key, value);
    else params.delete(key);
  }
  const qs = params.toString();
  history.replaceState(null, "", qs ? `?${qs}` : location.pathname);
}

async function loadList(reset = true) {
  if (state.loading) return;
  state.loading = true;
  const list = $("#cards");
  if (reset) {
    state.items = [];
    state.nextOffset = null;
    list.replaceChildren();
    for (let i = 0; i < 3; i += 1) list.appendChild(el("div", "skeleton"));
  }
  const f = readFilters();
  const params = new URLSearchParams({ scope: f.scope, limit: 20 });
  if (f.q) params.set("q", f.q);
  if (f.category && f.category !== "all") params.set("category", f.category);
  if (f.source) params.set("source", f.source);
  if (f.tracking) params.set("tracking", f.tracking);
  if (f.days) params.set("since", String(Math.floor(Date.now() / 1000) - Number(f.days) * 86400));
  if (!reset && state.nextOffset !== null) params.set("offset", state.nextOffset);

  try {
    const data = await api(`/api/events?${params}`);
    if (reset) list.replaceChildren();
    const items = data.items || [];
    state.items.push(...items);
    state.nextOffset = data.next_offset ?? null;
    for (const item of items) list.appendChild(buildCard(item));
    if (!state.items.length) {
      list.replaceChildren(el("div", "empty", f.q ? `没有匹配「${f.q}」的事件` : "这里还没有事件，等下一轮采集"));
    }
    const total = typeof data.total === "number" ? data.total : null;
    $("#result-line").textContent = state.items.length
      ? total !== null && total > state.items.length
        ? `共 ${total} 条 · 已显示 ${state.items.length} 条`
        : `共 ${state.items.length} 条`
      : "";
    renderMore();
  } catch (err) {
    if (err instanceof Unauthorized) return gotoLogin();
    list.replaceChildren();
    const box = el("div", "error-box", `加载失败：${err.message}`);
    const retry = el("button", "", "重试");
    retry.type = "button";
    retry.addEventListener("click", () => loadList(true));
    box.appendChild(retry);
    list.appendChild(box);
  } finally {
    state.loading = false;
  }
}

function renderMore() {
  const old = $("#more");
  if (old) old.remove();
  if (state.nextOffset === null) return;
  const btn = el("button", "more", "加载更多");
  btn.id = "more";
  btn.type = "button";
  btn.addEventListener("click", () => loadList(false));
  $("#cards").after(btn);
}

/* ---------- 顶栏 ---------- */

async function loadIdentity() {
  const me = await api("/api/me");
  const who = $("#who");
  if (who) who.textContent = me.username;
  for (const link of $$("[data-admin-link]")) link.hidden = me.role !== "admin";
  return me;
}

function fillPlatforms(items) {
  const select = $("#platform");
  if (!select || select.dataset.filled === "1") return;
  for (const source of items) {
    const option = document.createElement("option");
    option.value = source.id;
    option.textContent = source.name;
    select.appendChild(option);
  }
  select.dataset.filled = "1";
  select.value = readFilters().source;
  select.addEventListener("change", () => {
    writeFilters({ source: select.value });
    loadList(true);
  });
}

async function loadSources() {
  const strip = $("#sources");
  if (!strip) return;
  try {
    const data = await api("/api/sources");
    const items = data.items || [];
    fillPlatforms(items);
    const bad = items.filter((s) => s.error);
    strip.replaceChildren();
    if (!items.length) {
      strip.textContent = "暂无来源状态";
      return;
    }
    if (bad.length) {
      strip.classList.add("bad");
      strip.textContent = `${bad.length} 个来源采集异常`;
      strip.title = bad.map((s) => `${s.name}：${s.error}`).join("\n");
    } else {
      strip.classList.remove("bad");
      const latest = Math.max(...items.map((s) => s.succeeded_at || 0));
      strip.textContent = `${items.length} 个来源已更新 · ${relTime(latest)}`;
      strip.title = items.map((s) => `${s.name}：${absTime(s.succeeded_at) || "未成功"}`).join("\n");
    }
  } catch {
    strip.textContent = "";
  }
}

/* ---------- 通知 ---------- */

const notices = { cursor: 0, unread: 0, timer: null, open: false };

function setUnread(n) {
  notices.unread = n;
  const badge = $("#badge");
  if (!badge) return;
  badge.textContent = n > 99 ? "99+" : String(n);
  badge.hidden = n === 0;
}

async function loadNotices() {
  const body = $("#drawer-body");
  if (!body) return;
  body.replaceChildren(el("div", "empty", "加载中…"));
  try {
    const data = await api("/api/notifications?unread=0");
    setUnread(data.unread_count || 0);
    const items = (data.items || []).slice().reverse();
    body.replaceChildren();
    if (!items.length) {
      body.appendChild(el("div", "empty", "还没有提醒"));
      return;
    }
    for (const notice of items) {
      const link = el("a", "notice");
      link.href = `/?event=${notice.event_id}`;
      link.dataset.unread = notice.read_at ? "0" : "1";
      link.appendChild(el("p", "notice-title", notice.title));
      link.appendChild(el("p", "notice-impact", notice.impact));
      link.appendChild(el("div", "notice-time", relTime(notice.created_at)));
      link.addEventListener("click", async (event) => {
        event.preventDefault();
        try {
          await api(`/api/notifications/${notice.id}/read`, { method: "POST", body: {} });
          setUnread(Math.max(0, notices.unread - 1));
          link.dataset.unread = "0";
        } catch {
          /* 已读失败不阻塞跳转 */
        }
        location.href = `/?event=${notice.event_id}`;
      });
      body.appendChild(link);
    }
  } catch (err) {
    if (err instanceof Unauthorized) return gotoLogin();
    body.replaceChildren(el("div", "error-box", err.message));
  }
}

async function openDrawer(open) {
  notices.open = open;
  $("#drawer").dataset.open = open ? "1" : "0";
  $("#drawer-mask").dataset.open = open ? "1" : "0";
  if (open) await loadNotices();
}

async function pollNotices() {
  if (document.hidden) return;
  try {
    const data = await api(`/api/notifications?after=${notices.cursor}&unread=1&wait=20`);
    const items = data.items || [];
    if (items.length) {
      const fresh = items.filter((n) => n.id > notices.cursor);
      notices.cursor = Math.max(notices.cursor, ...items.map((n) => n.id));
      if (fresh.length) {
        toast(`新提醒：${fresh[fresh.length - 1].title}`);
        if (notices.open) loadNotices();
      }
    }
    setUnread(data.unread_count || 0);
  } catch (err) {
    if (err instanceof Unauthorized) return gotoLogin();
  }
  notices.timer = setTimeout(pollNotices, 800);
}

function bindLogout() {
  const out = $("#logout");
  if (!out) return;
  out.addEventListener("click", async () => {
    try {
      await api("/api/logout", { method: "POST", body: {} });
    } catch {
      /* 退出失败也回登录页 */
    }
    location.replace("/login");
  });
}

function bindNotices() {
  const bell = $("#bell");
  if (!bell) return;
  bell.addEventListener("click", () => openDrawer(true));
  $("#drawer-close").addEventListener("click", () => openDrawer(false));
  $("#drawer-mask").addEventListener("click", () => openDrawer(false));
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && notices.open) openDrawer(false);
  });
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) loadNotices();
  });
  pollNotices();
  setInterval(loadNotices, 120000);
}

/* ---------- 筛选栏 ---------- */

function bindFilters() {
  const form = $("#filters");
  if (!form) return;
  const input = $("#q");
  input.value = readFilters().q;

  let timer = null;
  input.addEventListener("input", () => {
    clearTimeout(timer);
    timer = setTimeout(() => {
      writeFilters({ q: input.value.trim() });
      loadList(true);
    }, 320);
  });

  form.addEventListener("submit", (event) => event.preventDefault());

  for (const chip of $$("[data-filter]")) {
    const key = chip.dataset.filter;
    const value = chip.dataset.value || "";
    const filters = readFilters();
    const current = filters[key] || "";
    const fallback =
      (key === "category" && value === "all") || (key === "days" && value === "7") || (key === "tracking" && value === "");
    if (current === value || (!current && fallback)) {
      chip.dataset.active = "1";
    }
    chip.addEventListener("click", (event) => {
      if (chip.tagName === "A") event.preventDefault();
      const group = $$(`[data-filter="${key}"]`);
      for (const other of group) delete other.dataset.active;
      chip.dataset.active = "1";
      writeFilters({ [key]: value });
      loadList(true);
    });
  }
}

/* ---------- 登录页 ---------- */

function bindLogin() {
  const form = $("#login-form");
  if (!form) return;
  const mode = { value: "login" };
  const tab = $("#panel-tab");
  const invite = $("#invite-field");
  const resetField = $("#reset-field");
  const submit = $("#submit");
  const errorBox = $("#form-error");
  const toReset = $("#to-reset");
  const toRegister = $("#to-register");

  function setMode(next) {
    mode.value = next;
    const isRegister = next === "register";
    const isReset = next === "reset";
    tab.textContent = isRegister ? "注册" : isReset ? "设置新密码" : "登录";
    submit.textContent = isRegister ? "用邀请码注册" : isReset ? "设置新密码" : "登录";
    invite.hidden = !isRegister;
    resetField.hidden = !isReset;
    $("#register-hint").hidden = !isRegister;
    toRegister.parentElement.hidden = isReset;
    const row = document.querySelector(".row-between");
    if (row) row.style.display = isReset ? "none" : "";
    $("#password").setAttribute("autocomplete", isReset ? "new-password" : "current-password");
    const label = document.querySelector('label[for="password"]');
    if (label) label.textContent = isReset ? "新密码" : "密码";
    errorBox.textContent = "";
    $("#username").focus();
  }

  toRegister.addEventListener("click", (event) => {
    event.preventDefault();
    setMode(mode.value === "register" ? "login" : "register");
  });

  if (toReset) {
    toReset.addEventListener("click", (event) => {
      event.preventDefault();
      if (mode.value === "reset") {
        setMode("login");
        return;
      }
      setMode("reset");
      $("#reset-field").querySelector("input").focus();
    });
  }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    errorBox.textContent = "";
    $("#username-error").textContent = "";
    $("#password-error").textContent = "";

    const username = $("#username").value.trim();
    const password = $("#password").value;
    if (!username) {
      $("#username-error").textContent = "请输入用户名";
      return;
    }
    if (!password) {
      $("#password-error").textContent = "请输入密码";
      return;
    }

    if (mode.value === "reset" && !$("#reset-token").value.trim()) {
      errorBox.textContent = "请输入管理员发放的一次性口令";
      return;
    }
    const body = { username, password };
    if (mode.value === "register") body.invite = $("#invite").value;
    if (mode.value === "reset") body.token = $("#reset-token").value.trim();

    submit.disabled = true;
    const label = submit.textContent;
    submit.textContent = mode.value === "register" ? "注册中…" : mode.value === "reset" ? "提交中…" : "登录中…";
    try {
      if (mode.value === "reset") {
        await api("/api/reset-password", { method: "POST", body });
        setMode("login");
        submit.disabled = false;
        $("#password").value = "";
        errorBox.textContent = "";
        toast("密码已重置，请用新密码登录");
        return;
      }
      await api(`/api/${mode.value}`, { method: "POST", body });
      const next = new URLSearchParams(location.search).get("next");
      const target = next && next.startsWith("/") ? next : "/";
      location.replace(target || "/");
    } catch (err) {
      submit.disabled = false;
      submit.textContent = label;
      if (/密码/.test(err.message)) $("#password-error").textContent = err.message;
      else if (/邀请码/.test(err.message)) errorBox.textContent = err.message;
      else if (/停用/.test(err.message)) errorBox.textContent = "账号已停用，请联系管理员";
      else errorBox.textContent = err.message;
    }
  });
}

/* ---------- 启动 ---------- */

function detectPerformance() {
  const cores = navigator.hardwareConcurrency || 4;
  if (cores <= 4) document.documentElement.dataset.glass = "lite";
}

async function bootApp() {
  detectPerformance();
  try {
    await loadIdentity();
  } catch (err) {
    if (err instanceof Unauthorized) return gotoLogin();
  }
  loadSources();
  bindNotices();
  bindLogout();
  bindFilters();
  await loadList(true);
  setInterval(loadSources, 60000);

  const target = new URLSearchParams(location.search).get("event");
  if (target) {
    const card = document.querySelector(`.card[data-id="${target}"]`);
    if (card) {
      const btn = card.querySelector(".ghost-btn");
      if (btn) btn.click();
      card.scrollIntoView({ block: "center", behavior: "smooth" });
    }
  }
}

/* ---------- 帮我找 ---------- */

const find = { id: null, timer: null, names: new Map() };

async function sourceNames() {
  if (find.names.size) return find.names;
  try {
    const data = await api("/api/sources");
    for (const item of data.items || []) find.names.set(item.id, item.name);
  } catch {
    /* 拿不到名称时退回来源 ID */
  }
  return find.names;
}

function sourceLabel(id) {
  return find.names.get(id) || id;
}

function renderSlot(source, items, options) {
  const slot = el("div", "slot");
  const head = el("div", "slot-head");
  head.appendChild(el("span", "", source.name || sourceLabel(source.source_id)));
  const stateText = SOURCE_STATE[source.status] || source.status;
  const badge = el("span", "slot-state", stateText);
  badge.dataset.state = source.status;
  head.appendChild(badge);
  slot.appendChild(head);

  if (items.length) {
    const list = el("ul", "slot-items");
    for (const item of items) {
      const li = el("li", "slot-item");
      const link = el("a", "slot-link", item.title);
      link.href = item.url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      li.appendChild(link);
      if (item.event_id) {
        const meta = el("div", "slot-meta");
        const jump = el("a", "slot-jump", "已回填原卡");
        jump.href = `/?event=${item.event_id}`;
        meta.appendChild(jump);
        if (options && options.canPush) {
          const push = el("button", "push push-sm", "推");
          push.type = "button";
          push.addEventListener("click", () => pushFromFind(item.event_id, push));
          meta.appendChild(push);
        }
        li.appendChild(meta);
      }
      list.appendChild(li);
    }
    slot.appendChild(list);
  } else {
    const note =
      source.status === "pending" || source.status === "running"
        ? "等待该来源返回…"
        : SOURCE_STATE_NOTE[source.status] || source.error || "暂无结果";
    slot.appendChild(el("div", "slot-hint", note));
  }
  return slot;
}

function renderFindResult(payload) {
  const slots = $("#slots");
  if (!slots) return;
  slots.replaceChildren();
  const items = payload.items || [];
  if (!payload.sources || !payload.sources.length) {
    slots.appendChild(el("div", "empty", "没有可查询的来源"));
    return;
  }
  for (const source of payload.sources) {
    const own = items.filter((item) => item.source_id === source.source_id);
    slots.appendChild(renderSlot(source, own, { canPush: true }));
  }
  renderFindActions(payload);
}

function renderFindActions(payload) {
  const bar = $("#find-actions");
  if (!bar) return;
  bar.replaceChildren();
  bar.hidden = false;
  const done = payload.status !== "running" && payload.status !== "pending";
  const count = (payload.items || []).length;
  const matched = (payload.items || []).filter((item) => item.event_id).length;
  const summary = done
    ? `查询完成 · 共 ${count} 条榜外结果，其中 ${matched} 条已回填原卡`
    : "正在并行查询各来源…";
  bar.appendChild(el("span", "find-summary", summary));
  if (done) {
    const share = el("button", "ghost-btn", "复制结果链接");
    share.type = "button";
    share.addEventListener("click", () => handleShare("search", payload.id, share));
    bar.appendChild(share);
    const again = el("button", "ghost-btn", "重新查询");
    again.type = "button";
    again.addEventListener("click", () => startSearch(payload.query));
    bar.appendChild(again);
  }
}

async function pushFromFind(eventId, button) {
  button.disabled = true;
  try {
    const updated = await api(`/api/events/${eventId}/push`, { method: "POST", body: {} });
    button.textContent = `已推 · ${updated.push_count} 人`;
    button.dataset.pushed = "1";
    toast("已入库，开始 48 小时追踪");
  } catch (err) {
    button.disabled = false;
    toast(err.message, "error");
  }
}

async function pollSearch(id) {
  if (find.id !== id) return;
  try {
    const payload = await api(`/api/searches/${id}`);
    if (find.id !== id) return;
    renderFindResult(payload);
    if (payload.status === "running") {
      find.timer = setTimeout(() => pollSearch(id), 1200);
    }
  } catch (err) {
    if (err instanceof Unauthorized) return gotoLogin();
    toast(err.message, "error");
  }
}

async function startSearch(query) {
  clearTimeout(find.timer);
  const slots = $("#slots");
  const bar = $("#find-actions");
  if (slots) {
    slots.replaceChildren();
    for (let i = 0; i < 3; i += 1) slots.appendChild(el("div", "slot skeleton"));
  }
  if (bar) {
    bar.hidden = false;
    bar.replaceChildren(el("span", "find-summary", "正在并行查询各来源…"));
  }
  try {
    await sourceNames();
    const started = await api("/api/searches", { method: "POST", body: { q: query } });
    find.id = started.id;
    find.query = query;
    const pending = (started.sources || []).map((id) => ({
      source_id: id,
      name: sourceLabel(id),
      status: "pending",
    }));
    renderFindResult({ id: started.id, status: "running", query, items: [], sources: pending });
    pollSearch(started.id);
  } catch (err) {
    if (err instanceof Unauthorized) return gotoLogin();
    if (slots) slots.replaceChildren();
    const box = el("div", "error-box", `查询失败：${err.message}`);
    if (slots) slots.appendChild(box);
  }
}

function bindFind() {
  const form = $("#find-form");
  if (!form) return;
  const input = $("#find-q");
  const initial = new URLSearchParams(location.search).get("q");
  if (initial) {
    input.value = initial;
    startSearch(initial);
  }
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    const query = input.value.trim();
    if (!query) {
      toast("请输入要查的事件", "error");
      return;
    }
    writeFilters({ q: query });
    startSearch(query);
  });
}

/* ---------- 分享页 ---------- */

async function bootShare(token) {
  const slots = $("#slots");
  const cardBox = $("#share-card");
  const note = $("#share-note");
  try {
    const data = await api(`/api/shares/${token}`);
    if (note) note.textContent = `${data.shared_by} 分享的内容`;
    if (data.kind === "search") {
      await sourceNames();
      if (slots) {
        slots.hidden = false;
        renderFindResult(data.search);
      }
    } else if (data.kind === "event") {
      if (cardBox) {
        cardBox.hidden = false;
        cardBox.appendChild(buildCard(data.event));
      }
    }
  } catch (err) {
    if (err instanceof Unauthorized) return gotoLogin();
    if (note) note.textContent = `分享打不开：${err.message}`;
  }
}

/* ---------- 管理员页 ---------- */

function fmtTime(seconds) {
  return seconds ? absTime(seconds) : "—";
}

async function bootAdmin() {
  const me = await loadIdentity();
  if (me.role !== "admin") {
    const box = $("#admin-body");
    if (box) box.replaceChildren(el("div", "error-box", "需要管理员权限"));
    return;
  }
  const body = $("#admin-body");
  const users = $("#admin-users");
  const inviteBox = $("#invite-result");
  const audit = $("#admin-audit");

  const rotate = $("#rotate-invite");
  if (rotate) {
    rotate.addEventListener("click", async () => {
      if (!window.confirm("轮换后旧邀请码立即失效，确定继续？")) return;
      rotate.disabled = true;
      try {
        const data = await api("/api/admin/invite", { method: "POST", body: {} });
        inviteBox.hidden = false;
        inviteBox.replaceChildren(
          el("span", "hint", "新邀请码（只显示这一次）："),
          el("code", "invite-code", data.invite),
        );
        toast("邀请码已轮换");
        loadAudit();
      } catch (err) {
        toast(err.message, "error");
      } finally {
        rotate.disabled = false;
      }
    });
  }

  function renderUsers(items) {
    users.replaceChildren();
    for (const user of items) {
      const row = el("div", "admin-row");
      row.appendChild(el("span", "admin-name", user.username));
      const role = el("span", "tag", user.role === "admin" ? "管理员" : "成员");
      role.dataset.role = user.role;
      row.appendChild(role);
      row.appendChild(el("span", "admin-state", user.active ? "启用" : `停用 ${fmtTime(user.disabled_at)}`));
      row.appendChild(el("span", "admin-time", `加入 ${fmtTime(user.created_at)}`));
      const actions = el("div", "admin-actions");
      const toggle = el("button", "ghost-btn", user.active ? "停用" : "启用");
      toggle.type = "button";
      toggle.addEventListener("click", () => act(user, user.active ? "disable" : "enable", toggle));
      actions.appendChild(toggle);
      const reset = el("button", "ghost-btn", "重置口令");
      reset.type = "button";
      reset.addEventListener("click", () => act(user, "reset-token", reset));
      actions.appendChild(reset);
      row.appendChild(actions);
      users.appendChild(row);
    }
  }

  async function act(user, action, button) {
    button.disabled = true;
    try {
      const data = await api(`/api/admin/users/${user.id}/${action}`, { method: "POST", body: {} });
      if (action === "reset-token") {
        window.prompt(`一次性重置口令（30 分钟有效），发给 ${data.username}`, data.token);
      } else {
        toast(action === "disable" ? `已停用 ${user.username}` : `已启用 ${user.username}`);
        refresh();
      }
      loadAudit();
    } catch (err) {
      toast(err.message, "error");
    } finally {
      button.disabled = false;
    }
  }

  async function loadAudit() {
    if (!audit) return;
    try {
      const data = await api("/api/admin/audit?limit=30");
      audit.replaceChildren();
      for (const row of data.items || []) {
        const li = el("li");
        li.appendChild(el("span", "audit-action", row.action));
        li.appendChild(el("span", "audit-detail", row.detail || row.target || ""));
        li.appendChild(el("span", "audit-time", fmtTime(row.created_at)));
        audit.appendChild(li);
      }
      if (!audit.children.length) audit.appendChild(el("li", "hint", "暂无记录"));
    } catch {
      /* 审计失败不影响主操作 */
    }
  }

  async function refresh() {
    try {
      const data = await api("/api/admin/users");
      renderUsers(data.items || []);
    } catch (err) {
      body.replaceChildren(el("div", "error-box", `加载失败：${err.message}`));
    }
  }

  await refresh();
  loadAudit();
}

document.addEventListener("DOMContentLoaded", () => {
  const page = document.body.dataset.page;
  if (page === "login") bindLogin();
  else if (page === "find") {
    detectPerformance();
    api("/api/me")
      .then(loadIdentity)
      .catch((err) => {
        if (err instanceof Unauthorized) gotoLogin();
      });
    bindNotices();
    bindLogout();
    loadSources();
    bindFind();
  } else if (page === "app") bootApp();
  else if (page === "admin") {
    detectPerformance();
    loadIdentity().catch((err) => {
      if (err instanceof Unauthorized) gotoLogin();
    });
    bindNotices();
    bindLogout();
    bootAdmin().catch((err) => {
      if (err instanceof Unauthorized) return gotoLogin();
      const box = $("#admin-body");
      if (box) box.replaceChildren(el("div", "error-box", err.message));
    });
  } else if (page === "share") {
    detectPerformance();
    loadIdentity().catch((err) => {
      if (err instanceof Unauthorized) gotoLogin();
    });
    bindNotices();
    bindLogout();
    bootShare(location.pathname.split("/").filter(Boolean).pop() || "");
  }
});
