/* ledian 前端逻辑 · 原生 ES 模块，无构建步骤。
   接口约定见 docs/frontend-spec.md 与 README 的 API 表。 */

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

const STATUS_TEXT = { candidate: "候选池", qualified: "新入围", saved: "已入库" };

// 提醒轮询：请求成功按 800ms 续拉；失败则指数退避，最多 30s 一次，
// 避免服务重启或断网时以约 1 QPS 一直锤同一个接口。
const RETRY_MIN = 800;
const RETRY_MAX = 30000;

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

  const reason = card.qualification;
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

  return wrap;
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
    const tag = button.closest(".card").querySelector(".card-head .tag");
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
    $("#result-line").textContent = state.items.length ? `已显示 ${state.items.length} 条` : "";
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

const notices = { cursor: 0, unread: 0, timer: null, open: false, backoff: RETRY_MIN };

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
  let failed = false;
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
    notices.backoff = RETRY_MIN;
  } catch (err) {
    if (err instanceof Unauthorized) return gotoLogin();
    failed = true;
  }
  const wait = failed ? notices.backoff : RETRY_MIN;
  if (failed) notices.backoff = Math.min(notices.backoff * 2, RETRY_MAX);
  notices.timer = setTimeout(pollNotices, wait);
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
  const submit = $("#submit");
  const errorBox = $("#form-error");

  $("#to-register").addEventListener("click", (event) => {
    event.preventDefault();
    mode.value = mode.value === "login" ? "register" : "login";
    const isRegister = mode.value === "register";
    tab.textContent = isRegister ? "注册" : "登录";
    submit.textContent = isRegister ? "用邀请码注册" : "登录";
    invite.hidden = !isRegister;
    $("#register-hint").hidden = !isRegister;
    $("#to-register").parentElement.firstChild.textContent = isRegister ? "已有账号？" : "还没有账号？";
    $("#to-register").textContent = isRegister ? "去登录" : "注册";
    errorBox.textContent = "";
    form.querySelector("#username").focus();
  });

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

    const body = { username, password };
    if (mode.value === "register") body.invite = $("#invite").value;

    submit.disabled = true;
    const label = submit.textContent;
    submit.textContent = mode.value === "register" ? "注册中…" : "登录中…";
    try {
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

function bindFind() {
  const form = $("#find-form");
  if (!form) return;
  const platforms = ["微博", "知乎", "抖音", "今日头条", "新闻"];
  const slots = $("#slots");
  const explain = $("#find-note");

  const render = (query) => {
    slots.replaceChildren();
    for (const name of platforms) {
      const slot = el("div", "slot");
      const head = el("div", "slot-head");
      head.appendChild(el("span", "", name));
      head.appendChild(el("span", "slot-state", "暂不可用"));
      slot.appendChild(head);
      slot.appendChild(el("div", "slot-hint", `后台尚无榜外查询接口，无法查询「${query}」`));
      slots.appendChild(slot);
    }
  };

  form.addEventListener("submit", (event) => {
    event.preventDefault();
    const query = $("#find-q").value.trim();
    if (!query) return;
    render(query);
    explain.hidden = false;
    explain.textContent = "说明：即时榜外查询需要后端提供 /api/find 接口（见 docs/frontend-spec.md 的 API-7），当前仅完成前端占位。";
  });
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
});
