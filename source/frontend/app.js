"use strict";
const $ = (s) => document.querySelector(s),
  modal = $("dialog");
const pages = [
  "Overview",
  "Financial Audit",
  "Scenario Analysis",
  "Risk Register",
  "Document Review",
  "Action Tracker",
  "Reports",
  "Plan vs actual",
  "Review history",
  "Unit economics",
  "Settings",
];
let ru = true,
  dark = true,
  page = 0,
  state,
  api,
  dirty = false,
  busy = false,
  observer,
  timer;
let chosen = "Base",
  driver = "Cash",
  filter = "All",
  category = "All",
  status = "Active";
const L = (en, russian) => (ru ? russian : en);
const t = (k) => k === "Settings" ? L("Settings", "Настройки") :
  (Object.hasOwn(state.labels, k) ? state.labels[k] : k);
const esc = (v) =>
  String(v ?? "").replace(
    /[&<>"']/g,
    (x) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        x
      ],
  );
const number = (v, digits = 2) =>
  Number(v).toLocaleString(ru ? "ru-RU" : "en-US", {
    maximumFractionDigits: digits,
  });
// One formatter per current precision/notation, not one per table cell.
// Only formatting options are retained; cached instances never contain amounts.
let currencyKey;
const currencyFormats = new Map();
function money(v, compact = false) {
  if (v == null) return "N/A";
  const amount = Number(v);
  const options = {
    style: "currency",
    currency: state.rate.target,
    maximumFractionDigits: state.digits,
    minimumFractionDigits: compact ? 0 : state.digits,
  };
  if (compact && Math.abs(amount) < 1e6)
    options.maximumFractionDigits = Math.abs(amount) < 1 ? state.digits : 0;
  if (compact && Math.abs(amount) >= 1e6)
    Object.assign(options, { notation: "compact", maximumFractionDigits: 2 });
  const key = [ru, state.rate.target, state.digits].join(":");
  if (key !== currencyKey) {
    currencyKey = key;
    currencyFormats.clear();
  }
  const format = !compact ? "full" : options.notation || options.maximumFractionDigits;
  if (!currencyFormats.has(format))
    currencyFormats.set(format, new Intl.NumberFormat(ru ? "ru-RU" : "en-US", options));
  return currencyFormats.get(format).format(amount);
}
function btn(action, text, arg = "", style = "") {
  return (
    '<button type="button" class="' +
    style +
    '" data-do="' +
    action +
    '" data-arg="' +
    esc(arg) +
    '">' +
    esc(text) +
    "</button>"
  );
}
function monthNumber(month) {
  return String(month).padStart(2, "0");
}
function select(name, options, value, format = t, accessibleName = t(name)) {
  return (
    '<select aria-label="' +
    esc(accessibleName) +
    '" name="' +
    name +
    '">' +
    options
      .map(
        (o) =>
          '<option value="' +
          esc(o) +
          '" ' +
          (o === value ? "selected" : "") +
          ">" +
          esc(format(o)) +
          "</option>",
      )
      .join("") +
    "</select>"
  );
}
function input(k, v = "", type = "text", required = false) {
  return (
    "<label>" +
    esc(t(k)) +
    '<input autocomplete="off" type="' +
    type +
    '" name="' +
    k +
    '" value="' +
    esc(v) +
    '" ' +
    (required ? "required" : "") +
    "></label>"
  );
}
function choice(k, options, v) {
  return "<label>" + esc(t(k)) + select(k, options, v) + "</label>";
}
function toast(text) {
  const box = $("#toast");
  box.textContent = text;
  box.hidden = false;
  clearTimeout(timer);
  timer = setTimeout(() => (box.hidden = true), 3200);
}
const paths = {
  menu: "M4 6h16M4 12h16M4 18h16",
  more: "M5 12h1m5 0h1m5 0h1",
  home: "M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z",
  audit: "M14 21H5V3h14v8M8 8h7M8 12h4m1 5 3 3 5-6",
  chart: "M3 3v18h18M6 17l5-6 4 2 6-7",
  file: "M5 3h9l5 5v13H5zM14 3v6h5M8 13h8m-8 4h8",
  check: "m3 7 2 2 4-4m3 3h9M3 16l2 2 4-4m3 3h9",
  units: "M3 19v-5h4v5zM10 19V9h4v10zM17 19V4h4v15z",
  grid: "M3 4h18v16H3zM3 9h18M9 9v11M3 14h18",
  time: "M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 6v7l4 2",
  settings: "M4 6h16M4 12h16M4 18h16M8 3v6m8 0v6m-7 0v6",
  panel: "M3 4h18v16H3zM10 4v16",
  pin: "m8 3 8 0-1 6 4 4v2H5v-2l4-4zM12 15v7",

  search: "M18 10a8 8 0 1 1-16 0 8 8 0 1 1 16 0M16 16l6 6",
  shield: "M12 2 3 6v5q1 7 9 11 8-4 9-11V6zM8 12l3 3 5-6",
  sun: "M17 12a5 5 0 1 1-10 0 5 5 0 1 1 10 0M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1 1m12 12 1 1M5 19l1-1M18 6l1-1",
  moon: "M20 15A9 9 0 0 1 9 3a9 9 0 1 0 11 12z",
  save: "M3 3h14l4 4v14H3zM7 3v6h9V3M7 21v-8h10v8",
  expand: "M3 9V3h6m6 0h6v6M3 15v6h6m6 0h6v-6",
  edit: "M4 20l5-1L21 7l-4-4L5 15zM14 6l4 4",
  arrow: "M4 12h16m-6-6 6 6-6 6",
  down: "M6 9l6 6 6-6",
  download: "M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5",
};
function glyph(key) {
  return (
    '<svg class="icon" aria-hidden="true" viewBox="0 0 24 24"><path d="' +
    paths[key] +
    '"/></svg>'
  );
}
function tool(cmd, icon, label, only = false) {
  return (
    '<button data-do="' +
    cmd +
    '" title="' +
    esc(label) +
    '" aria-label="' +
    esc(label) +
    '">' +
    glyph(icon) +
    (only ? "" : "<span>" + esc(label) + "</span>") +
    "</button>"
  );
}
const rail = $("#rail");
let railHovered = false;
let railPinned = false;
const sectionIcons = [
  "home", "audit", "chart", "shield", "file",
  "check", "download", "grid", "time", "units", "settings",
];
function navigation(sheet = false) {
  const groups = [
    [L("Planning", "Планирование"), [0, 9, 7, 2]],
    [L("Review", "Проверка"), [1, 3, 4, 5]],
    [L("Results", "Результаты"), [6, 8]],
    [L("Application", "Приложение"), [10]],
  ];
  const section = (i) => {
    const title = esc(t(pages[i]));
    return (
      '<button data-do="nav" data-arg="' + i + '" title="' + title + '" aria-label="' + title + '" ' +
      (i === page ? 'aria-current="page"' : "") + ">" +
      glyph(sectionIcons[i]) + "<span>" + title + "</span></button>"
    );
  };
  return (
    '<nav aria-label="' + L("Workspace sections", "Разделы проекта") +
    '" class="' + (sheet ? "sheetNav" : "sections") + '">' +
    groups.map(([name, indices]) =>
      '<div class="navGroup" role="group" aria-label="' + name + '">' +
      '<div class="navLabel" aria-hidden="true">' + name + "</div>" +
      indices.map(section).join("") + "</div>",
    ).join("") + "</nav>"
  );
}
function revealRail(reveal) {
  const expanded = railPinned || (displayPref("sidebar") !== "compact" && reveal);
  if (rail.classList.contains("expanded") === expanded) return;
  rail.classList.toggle("expanded", expanded);
  $('[data-do="toggleRail"]')?.setAttribute("aria-expanded", expanded);
}

function pinRail(pin) {
  railPinned = pin;
  $("#workspace").classList.toggle("railPinned", pin);
  revealRail(pin || (displayPref("sidebar") === "auto" && (railHovered || !!rail.querySelector(":focus-visible"))));
  syncRailControls();
}

// Both locks use the same allowlisted preference as Settings. Keep the compact
// pin on the icon axis even when a mouse has already opened the menu.
function applySidebar() {
  const mode = displayPref("sidebar");
  if (mode !== "auto") railHovered = false;
  pinRail(mode === "pinned");
}

function syncRailControls() {
  const compact = displayPref("sidebar") === "compact";
  const pin = rail.querySelector('[data-do="pin"]');
  if (!pin) return; // Initial preference read precedes the first view.
  const icons = rail.querySelector('[data-do="pinCompact"]');
  const release = L("Return to auto-expand", "Вернуть автораскрытие");
  icons.setAttribute("aria-pressed", compact);
  icons.title = compact ? release : L("Pin icons only", "Закрепить только значки");
  pin.setAttribute("aria-pressed", railPinned);
  pin.title = railPinned ? release : L("Pin menu open", "Закрепить открытое меню");
  const toggle = $('[data-do="toggleRail"]');
  toggle.title = compact ? L("Pin menu open", "Закрепить открытое меню")
    : railPinned ? L("Pin icons only", "Закрепить только значки")
    : L("Toggle menu", "Показать или скрыть меню");
  toggle.setAttribute("aria-label", toggle.title);
  updateRailHint();
}

function renderRail() {
  // Retain the hit area, scroll and animation while switching pages.
  if (rail.lang !== document.documentElement.lang) {
    rail.lang = document.documentElement.lang;
    rail.innerHTML = navigation() +
      '<div class="railModes" role="group" aria-label="' + L("Sidebar", "Боковое меню") + '">' +
      tool("pinCompact", "pin", L("Icons only", "Только значки")) +
      tool("pin", "panel", L("Pin menu open", "Закрепить открытое меню"), true) + "</div>";
  }
  const selected = rail.querySelector("[aria-current]");
  if (selected?.dataset.arg !== String(page)) {
    selected?.removeAttribute("aria-current");
    rail.querySelector('[data-arg="' + page + '"]').setAttribute("aria-current", "page");
  }
  const tasks = rail.querySelector('[data-arg="5"]');
  const openCount = state.actions.filter((a) => a.Status !== "Done").length;
  let count = tasks.querySelector(".openCount");
  if (!count) {
    count = document.createElement("small");
    count.className = "openCount";
    tasks.append(count);
  }
  count.hidden = !openCount;
  if (count.textContent !== String(openCount)) count.textContent = openCount;
  tasks.setAttribute("aria-label", t(pages[5]) +
    (openCount ? L(" · Open: ", " · Открыто: ") + openCount : ""));
  const toggle = $('[data-do="toggleRail"]');
  toggle.setAttribute("aria-controls", "rail");
  toggle.setAttribute("aria-expanded", rail.classList.contains("expanded"));
  tasks.title = tasks.getAttribute("aria-label");
  syncRailControls();
}

function masthead() {
  if (page === 10)
    return '<div class="intro"><div class="identity"><h1>' + t("Settings") + '</h1></div></div>';
  const title = page === 0 ? state.project.name : t(pages[page]);
  const subtitle = page === 0
    ? [state.projectFields.industry, state.projectFields.stage].filter(Boolean).join(" · ")
    : state.project.name;
  const fx = state.rate;
  const period =
    state.months.length +
    L(" mo.", " мес.") +
    " · " +
    (fx.source === fx.target
      ? fx.source
      : "1 " + fx.source + " = " + number(fx.rate, 12) + " " + fx.target);
  return (
    '<div class="intro"><div class="identity"><p class="meta"><span>' +
    esc(subtitle) +
    '</span><span class="period">' +
    esc(period) +
    "</span>" +
    (state.demo ? '<span class="demoMark">' + L("Synthetic data", "Демонстрационные данные") + "</span>" : "") +
    "</p><h1>" + esc(title) + "</h1></div>" +
    (page === 0 || page === 1
      ? '<div class="commands">' +
        tool("project", "edit", L("Edit plan", "Изменить план")) +
        '<button data-do="nav" data-arg="6">' +
        L("Reports", "Отчёты") + glyph("arrow") + "</button></div>"
      : "") +
    "</div>"
  );
}
// Navigation reuses the command bar. A fresh backend view still replaces it.
let headerLocale, headerTheme;
function themeLabel() {
  return dark ? L("Light", "Светлая") : L("Dark", "Тёмная");
}
function switchTheme() {
  dark = !dark;
  document.documentElement.dataset.theme = dark ? "dark" : "light";
  const button = $("header [data-do=theme]");
  button.title = themeLabel();
  button.setAttribute("aria-label", button.title);
  button.innerHTML = glyph(dark ? "sun" : "moon");
  headerTheme = dark;
  motion.theme(button.firstElementChild);
}
function renderHeader() {
  headerLocale = ru;
  headerTheme = dark;
  const search = L("Search", "Поиск");
  const shortcut = /Mac/.test(navigator.platform) ? "⌘ K" : "Ctrl K";
  $("header").innerHTML =
    '<div class="top">' +
    tool("toggleRail", "panel", L("Toggle menu", "Показать или скрыть меню"), true) +
    '<strong class="product">' +
    '<svg class="productMark" viewBox="0 0 64 64" aria-hidden="true" focusable="false">' +
    '<rect x="1" y="1" width="62" height="62" rx="14" fill="#1d1d1f" stroke="#bdcaff" stroke-opacity=".42" stroke-width="1"/>' +
    '<g transform="translate(0 1)"><path fill="#f5f2ea" d="M14 19a6 6 0 0 1 6-6h18l8 8-5 5-6-6H21v24h6l7 7H20a6 6 0 0 1-6-6Z"/>' +
    '<path fill="#bdcaff" d="M25 35l5-5 7 7 13-13 5 5-18 18z"/>' +
    '</g></svg><span>Project Auditor</span></strong>' +
    tool("sectionMenu", "menu", L("Sections", "Разделы"), true) +
    '<button class="brand" data-do="files" aria-haspopup="dialog" title="' +
    esc(state.project.name) + '">' +
    '<span>' + L("Project files", "Файлы проекта") + '</span>' + glyph("down") +
    (dirty ? '<i class="unsaved" role="img" aria-label="' +
      L("Unsaved", "Не сохранено") + '"></i>' : "") + '</button>' +
    tool("save", "save", L("Save", "Сохранить")) +
    '<button data-do="search" aria-haspopup="dialog" aria-label="' + search + '">' +
    glyph("search") + "<span>" + search + '</span><kbd aria-hidden="true">' +
    shortcut + "</kbd></button>" +
    '<div class="tools">' +
    tool("privacy", "shield", L("Local only", "Локально")) +
    '<button data-do="fx" aria-haspopup="dialog" title="' +
    L("Reporting currency", "Валюта отчёта") + '">' +
    esc(state.rate.target) + glyph("down") + "</button>" +
    btn("language", ru ? "EN" : "RU") +
    tool("theme", dark ? "sun" : "moon", themeLabel(), true) +
    tool("settings", "settings", L("Settings", "Настройки"), true) + "</div></div>";
}
function render(refreshHeader = false) {
  const layout = motion.measure();
  document.body.classList.remove("viewing");
  observer?.disconnect();
  observer = null;
  document.documentElement.lang = ru ? "ru" : "en";
  document.documentElement.dataset.theme = dark ? "dark" : "light";
  if (refreshHeader || headerLocale !== ru || headerTheme !== dark) renderHeader();
  renderRail();
  const direction = motion.beginChapter(layout);
  $("main").innerHTML =
    masthead() +
    [
      overview,
      audit,
      scenarios,
      risks,
      documents,
      actions,
      reports,
      performanceView,
      historyView,
      economicsView,
      preferencesView,
    ][page]();
  $("main").querySelectorAll(".segment button, [data-do=basis]").forEach((button) => {
    button.setAttribute("aria-pressed", button.classList.contains("active"));
  });
  if (page === 0 || page === 2) mountChart();
  if (page === 1) mountAudit();
  enhanceTables();
  motion.render(layout, direction);
}
let onLoad;
function run(op, data = {}, focus = "") {
  if (busy) return;
  busy = true;
  const finish = (answer) => {
    busy = false;
    queueMicrotask(flushPrefs);
    onLoad = null;
    $("#operation").hidden = true;
    $("main").removeAttribute("aria-busy");
    const result = JSON.parse(answer);
    if (result.cancelled) return;
    if (result.error) {
      if (modal.open) {
        const field = modal
          .querySelector("form")
          .elements.namedItem(result.field || "");
        if (field?.focus) {
          const tab = field.closest("[data-section]");
          if (tab) selectPlanTab(tab.dataset.section);
          field.setAttribute("aria-invalid", "true");
          field.focus();
        }
        const alert = $("#error");
        alert.textContent = result.error;
        alert.scrollIntoView({ block: "nearest" });
        // The sticky alert can cover a field that was visible before validation.
        if (field === document.activeElement && modal.classList.contains("drawer")) {
          const box = field.getBoundingClientRect();
          if (box.bottom + 8 > alert.getBoundingClientRect().top ||
              box.top < modal.querySelector(".sectionbar").getBoundingClientRect().bottom) {
            field.scrollIntoView({ block: "center" });
          }
        }
      } else toast(result.error);
      return;
    }
    if (result.saved) {
      const wasDirty = dirty;
      dirty = result.dirty;
      if (dirty !== wasDirty) {
        const action = document.activeElement?.closest("header [data-do]")?.dataset.do;
        renderHeader();
        renderRail();
        if (action) $("header [data-do=" + action + "]")?.focus({preventScroll: true});
      }
      toast(op === "backup" ? L("Encrypted backup verified", "Зашифрованная копия проверена")
        : dirty && data.kind === "audit" ? L("Copy saved without the document. The session still has unsaved data.",
          "Копия сохранена без документа. В сеансе остались несохранённые данные.")
        : L("File saved", "Файл сохранён"));
      return;
    }
    modal.close();
    modal.replaceChildren();
    state = result.view;
    if (["risk", "delete", "demo", "import", "open", "new", "template", "restore"].includes(op))
      selectedCell = "";
    dirty = result.dirty;
    if (["demo", "import", "open", "new", "template", "restore"].includes(op)) {
      page = 0;
      filter = category = "All";
      status = "Active";
      chosen = "Base";
      bridgeMonth = entryMonth = null;
    }
    render(true);
    if (focus) $(focus)?.focus({preventScroll: true});
    if (op !== "view")
      toast(
        op === "backup"
          ? L("Encrypted backup verified", "Зашифрованная копия проверена")
          : op === "restore"
          ? L("Restored in memory. Save a working copy.", "Восстановлено в памяти. Сохраните рабочую копию.")
          : op === "lock_session"
          ? L("Restricted until exit", "Ограничения включены до выхода")
          : op === "write"
          ? L("File saved", "Файл сохранён")
          : L("Updated in memory", "Обновлено в памяти"),
      );
  };
  const decrypt = op === "open" || op === "restore";
  const isImport = op === "import" || op === "brief" || decrypt;
  const backgroundSave = op === "backup" || (op === "write" && ["audit", "xlsx", "csv", "jira", "json", "html", "pdf"].includes(data.kind));
  if (isImport || backgroundSave) {
    if (modal.open) modal.close();
    onLoad = finish;
    const pending = (answer) => {
      if (onLoad !== finish) return;
      if (!JSON.parse(answer).pending) return finish(answer);
      const box = $("#operation");
      box.querySelector("span").textContent = decrypt ? L("Opening encrypted copy…", "Открываю зашифрованную копию…")
        : isImport ? L("Importing file…", "Импорт файла…")
        : op === "backup" || data.kind === "audit" ? L("Encrypting and writing…", "Шифрование и запись…")
        : L("Preparing report…", "Собираю отчёт…");
      const button = box.querySelector("button");
      button.hidden = !isImport;
      button.disabled = !isImport;
      button.textContent = L("Cancel", "Отменить");
      button.onclick = () => {
        button.disabled = true;
        box.querySelector("span").textContent = L("Cancelling…", "Отменяю…");
        api.stop_load();
      };
      box.hidden = false;
      $("main").setAttribute("aria-busy", "true");
    };
    if (isImport) api.begin_load(op, ru, pending);
    else api.begin_save(data.kind || "audit", op === "backup",
      data.includeDocument === true, data.includeAssignees === true, ru, pending);
  } else api.request(JSON.stringify({ ru, op, data }), finish);
}
window.addEventListener("DOMContentLoaded", () => {
  new QWebChannel(qt.webChannelTransport, (channel) => {
    api = channel.objects.audit;
    api.loadFinished.connect((result) => onLoad?.(result));
    api.preferences("", "", (result) => {
      const reply = JSON.parse(result);
      prefs = reply.values;
      privacyFallback = reply.privacyFallback;
      ru = prefs.language === "ru";
      updatePalette();
      updateMotionPreference();
      applySidebar();
      run("view");
    });
  });
});
