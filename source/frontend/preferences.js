const systemTheme = matchMedia("(prefers-color-scheme: dark)");
const systemMotion = matchMedia("(prefers-reduced-motion: reduce)");
const reducedMotion = new class extends EventTarget {
  get matches() { return systemMotion.matches || prefs.motion === "reduced"; }
};
let prefs = {
  theme: "dark", language: "ru", motion: "system",
  sidebar: "auto", restricted_start: "off",
};
let savingPref = false, languageRefresh = false, privacyFallback = false;
const pendingPrefs = new Map();
function updateMotionPreference() {
  const reduced = reducedMotion.matches;
  const root = document.documentElement;
  if (root.hasAttribute("data-less-motion") === reduced) return;
  root.toggleAttribute("data-less-motion", reduced);
  reducedMotion.dispatchEvent(new Event("change"));
}
systemMotion.addEventListener("change", updateMotionPreference);
function updatePalette(theme = prefs.theme) {
  const next = theme === "system" ? systemTheme.matches : theme === "dark";
  if (next !== dark && $("header [data-do=theme]")) switchTheme();
  else {
    dark = next;
    document.documentElement.dataset.theme = dark ? "dark" : "light";
  }
}
systemTheme.addEventListener("change", () => { if (prefs.theme === "system") updatePalette(); });
function displayPref(key) {
  // A separate placeholder lets the user explicitly save either On or Off
  // when the stored startup value could not be read.
  return pendingPrefs.get(key) ?? (key === "restricted_start" && privacyFallback ? "" : prefs[key]);
}
function setPref(key, value) {
  // A second selection may arrive before the first native acknowledgement.
  // Keep the latest intent per control, including reversals of pending edits.
  if (!Object.hasOwn(prefs, key)) return;
  if (value === displayPref(key)) return;
  pendingPrefs.set(key, value);
  flushPrefs();
}
function flushPrefs() {
  if (busy || savingPref) return;
  if (!pendingPrefs.size) {
    if (languageRefresh) {
      languageRefresh = false;
      ru = prefs.language === "ru";
      run("view", {}, page === 10 ? "[data-pref=language]" : "");
    }
    return;
  }
  const [key, value] = pendingPrefs.entries().next().value;
  savingPref = true;
  if (key === "theme") updatePalette(value);
  api.preferences(key, value, (result) => {
    savingPref = false;
    if (pendingPrefs.get(key) === value) pendingPrefs.delete(key);
    const reply = JSON.parse(result);
    if (reply.error) {
      if (key === "theme") updatePalette();
      toast(reply.error);
    } else {
      const before = prefs;
      prefs = reply.values;
      privacyFallback = reply.privacyFallback;
      if (before.theme !== prefs.theme) updatePalette();
      if (before.motion !== prefs.motion) updateMotionPreference();
      if (before.sidebar !== prefs.sidebar) {
        if (prefs.sidebar !== "auto") railHovered = false;
        pinRail(prefs.sidebar === "pinned");
      }
      if (before.language !== prefs.language) languageRefresh = true;
    }
    syncPreferenceControls();
    flushPrefs();
  });
}
function syncPreferenceControls() {
  document.querySelectorAll("[data-pref]").forEach((el) => {
    el.value = displayPref(el.dataset.pref);
    if (!privacyFallback) el.querySelector("option:disabled")?.remove();
  });
  const warning = $("#privacyFallback");
  if (warning) warning.hidden = !privacyFallback;
}
function preferenceRow(key, title, caption, values) {
  const selected = displayPref(key);
  const placeholder = key === "restricted_start" && privacyFallback
    ? '<option value="" disabled' + (!selected ? " selected" : "") + '>' +
      L("On (safe default)", "Включён временно") + '</option>' : "";
  return '<label class="prefRow"><span><strong>' + esc(title) + '</strong>' +
    (caption ? '<small>' + esc(caption) + '</small>' : '') + '</span><select data-pref="' + key + '" aria-label="' + esc(title) + '">' +
    placeholder + values.map(([value, name]) =>
      '<option value="' + value + '"' + (selected === value ? " selected" : "") + '>' +
      esc(name) + '</option>').join("") + '</select></label>';
}
function preferencesView() {
  const heading = (title, body) => '<section class="prefSection"><h2>' + esc(title) + '</h2>' +
    body + '</section>';
  const system = L("Follow system", "Как в системе");
  return '<div class="preferences">' +
    heading(L("Appearance", "Внешний вид"),
      preferenceRow("theme", L("Theme", "Тема"), L("Does not change reports.", "Не влияет на отчёты."),
        [["dark", L("Dark", "Тёмная")], ["light", L("Light", "Светлая")], ["system", system]]) +
      preferenceRow("language", L("Language", "Язык"), L("Interface and reports.", "Интерфейс и отчёты."),
        [["ru", "Русский"], ["en", "English"]]) +
      preferenceRow("sidebar", L("Sidebar", "Боковое меню"), L("Auto opens on hover or keyboard focus.", "Авто: при наведении или фокусе с клавиатуры."),
        [["auto", L("Auto-expand", "Автоматически")],
          ["compact", L("Compact", "Компактное")], ["pinned", L("Pinned", "Закреплённое")]]) +
      preferenceRow("motion", L("Animations", "Анимации"),
        "",
        [["system", system], ["reduced", L("Reduce motion", "Уменьшить движение")]])) +
    heading(L("Privacy", "Конфиденциальность"),
      '<p id="privacyFallback" role="status"' + (privacyFallback ? "" : " hidden") + '>' +
      L("The saved startup setting could not be read. Restricted mode is the safe default until a valid choice is saved.",
        "Не удалось прочитать настройку запуска. До сохранения корректного значения используется ограниченный режим.") +
      '</p>' +
      preferenceRow("restricted_start", L("Restricted mode at startup", "Ограниченный режим при запуске"),
        L("After restart: blocks unencrypted exports and omits document text and tasks from copies.", "После перезапуска запрещает экспорт без шифрования и исключает текст документа и его задачи из копий."),
        [["off", L("Off", "Выключен")], ["on", L("On", "Включён")]]) +
      '<div class="prefRow"><span><strong>' + L("Current session", "Текущий сеанс") + '</strong><small>' +
      (state.restricted ? L("Restricted mode is active until exit.", "Ограниченный режим действует до выхода.") :
        L("Processing and settings stay on this computer.", "Обработка данных и настройки остаются на этом компьютере.")) +
      '</small></span>' + (state.restricted ? "" :
        btn("restrictSession", L("Restrict this session", "Ограничить сеанс"))) + '</div>') +
    heading(L("Current project", "Текущий проект"),
      '<div class="prefRow"><span><strong>' + L("Reporting currency", "Валюта отчёта") + '</strong></span>' +
      btn("fx", L("Change", "Изменить") + " · " + state.rate.target) + '</div>') +
    '</div>';
}
