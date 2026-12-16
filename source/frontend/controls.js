function dialog(title, body, op = "", extra = "") {
  const projectEditor = op === "project" || op === "new";
  if (projectEditor) {
    // When the page scrollbar disappears, don't resize and repaint the chart.
    const gap = innerWidth - document.documentElement.clientWidth;
    document.body.style.setProperty("--workspace-gutter", gap + "px");
  }
  modal.className = [
    "task",
    "risk",
    "actual",
    "scenario",
    "project",
    "new",
    "cohort",
  ].includes(op)
    ? "drawer"
    : "";
  modal.classList.toggle("projectEditor", projectEditor);
  modal.setAttribute("aria-label", title);
  modal.innerHTML =
    '<form autocomplete="off"><div class="sectionbar"><h2>' +
    esc(title) +
    "</h2>" +
    btn("close", "×", "", "close") +
    "</div>" +
    (projectEditor ? '<div class="editorFlow">' + body + '</div>' : body) +
    '<p id="error" role="alert"></p>' +
    (op
      ? '<div class="sectionbar">' +
        extra +
        '<button type="submit" class="primary">' +
        L("Apply", "Применить") +
        "</button></div>"
      : "") +
    "</form>";
  modal.querySelector(".close").setAttribute("aria-label", L("Close", "Закрыть"));
  const opening = !modal.open;
  if (opening) modal.showModal();
  else if (projectEditor) modal.querySelector(".close").focus({preventScroll: true});
  modal.scrollTop = 0;
  motion.sheet(opening);
  modal.querySelector("form").onsubmit = (e) => {
    e.preventDefault();
    if (!op) return;
    const values = Object.fromEntries(new FormData(e.target));
    modal
      .querySelectorAll("[aria-invalid]")
      .forEach((node) => node.removeAttribute("aria-invalid"));
    if (["project", "scenario", "new"].includes(op)) {
      for (const [k, v] of Object.entries(values)) {
        if (
          [
            "growth",
            "consumer_growth",
            "growth_limit",
            "stress_step",
            "discount_rate",
            "variance_limit",
            "budget_tolerance",
            "margin_drop_limit",
            "margin",
          ].includes(k)
        )
          values[k] = v.replace(",", ".");
        if (values[k] === "") values[k] = null;
      }
    }
    if (
      op === "scenario" &&
      state.models[chosen].inputs.consumer_units != null &&
      values.consumer_units == null
    ) {
      $("#error").textContent = L(
        "Enter B2C units, or 0 if unused.",
        "Укажите объём B2C или 0, если канал не используется.",
      );
      $("#error").scrollIntoView({ block: "nearest" });
      return;
    }
    if (op === "cohort") {
      values.churn = values.churn.replace(",", ".");
      run("cohort", { channel: activeId, inputs: values });
      return;
    }
    if (op === "risk") {
      for (const key of [
        "ResidualImpact", "ResidualProbability", "Strategy", "ReviewDate",
        "Trigger", "ControlEffectiveness", "Exposure", "MitigationCost",
      ])
        values[key] = values[key] || null;
    }
    if (op === "task") values.Due = values.Due || null;
    if (op === "actual") {
      run("actual", { month: activeId, inputs: values });
      return;
    }
    const data =
      op === "scenario"
        ? { case: chosen, inputs: values }
        : op === "risk"
          ? { previous: activeId, risk: values }
          : op === "task"
            ? { id: activeId, assignment: values }
            : values;
    run(op, data);
  };
}
// A monitor or window change can turn two columns into one while typing.
// Follow the active field after layout, not on every keystroke or scroll.
new ResizeObserver(() => {
  const field = document.activeElement;
  if (modal.open && field?.matches(".editorFlow :is(input, select)"))
    field.scrollIntoView({block: "nearest", inline: "nearest"});
}).observe(modal);
let activeId = null;
function currency() {
  const fx = state.rate;
  dialog(
    L("Reporting currency", "Валюта отчёта"),
    "<label>" +
      L("Display amounts in", "Показывать суммы в") +
      select("target", state.codes, fx.target, (x) => x) +
      '</label><label><span id="rateLabel"></span><input name="rate" inputmode="decimal" required></label><p>' +
      L(
        "Manual conversion. Inputs remain in ",
        "Курс вводится вручную. Исходные данные остаются в ",
      ) +
      fx.source +
      ".</p><p>" + L("Enter the rate without thousands separators.", "Введите курс без разделителей тысяч.") +
      '</p><output id="inverseRate" aria-live="polite"></output>',
    "currency",
  );
  const target = $("[name=target]"),
    rate = $("[name=rate]");
  function showInverse() {
    const raw = rate.value.trim();
    const format = ru ? /^[0-9]+(?:[.,][0-9]{1,12})?$/ : /^[0-9]+(?:\.[0-9]{1,12})?$/;
    const value = Number(raw.replace(",", "."));
    const output = $("#inverseRate");
    output.textContent = "";
    if (!rate.readOnly && format.test(raw) && value > 0 && value <= 1e9) {
      output.textContent = "1 " + target.value + " ≈ " +
        new Intl.NumberFormat(ru ? "ru-RU" : "en-US", {
          maximumSignificantDigits: 8,
        }).format(1 / value) + " " + fx.source;
    }
  }
  rate.oninput = showInverse;
  target.onchange = () => {
    rate.readOnly = target.value === fx.source;
    rate.value = rate.readOnly
      ? "1"
      : target.value === fx.target
        ? fx.rate
        : "";
    $("#rateLabel").textContent = "1 " + fx.source + " = … " + target.value;
    showInverse();
  };
  target.onchange();
}
function editor(op) {
  const model =
    op === "scenario" ? state.models[chosen].inputs : { ...state.project };
  if (op === "new") {
    for (const k of Object.keys(model)) model[k] = "";
    model.months = 12;
    model.growth_limit = 10;
    model.stress_step = 10;
    model.variance_limit = 15;
    model.budget_tolerance = 0;
    model.runway_min = 0;
    model.currency = ru ? "RUB" : "USD";
  }
  const form =
    op === "scenario"
      ? scenarioFields(model)
      : planFields(model);
  dialog(
    op === "new"
      ? L("New project", "Новый проект")
      : op === "project"
        ? t("Project")
        : t(chosen) + " · " + state.project.currency,
    (op === "new"
      ? "<p>" +
        L(
          "Complete the profile, horizon, sales and costs. Enter 0 for unused channels. Month-one statements and ledger are optional.",
          "Заполните профиль, срок, объёмы продаж и затраты. Для неиспользуемых каналов укажите 0. Данные первого месяца и реестр необязательны.",
        ) +
        "</p>"
      : op === "project"
        ? "<p>" +
          L(
            "Changing drivers resets scenarios. Editing or removing a finding clears its task. Changing the input currency relabels amounts and clears assignments.",
            "Смена параметров прогноза сбрасывает сценарии. При изменении или удалении замечания его задача сбрасывается. Смена исходной валюты меняет единицы без пересчёта и сбрасывает назначения.",
          ) +
          "</p>" +
          (state.demo ? "<p>" + L(
            "Edits stay in the synthetic workspace. Use New project for your own figures.",
            "Изменения сохраняются в демопроекте. Для своих данных создайте новый проект.",
          ) + "</p>" : "")
        : "") + form,
    op,
  );
}
function openSection(i, scope) {
  // A second click on the same chapter returns to its top without
  // rebuilding the current chart, table sort, inspector or in-flight cue.
  if (Number(i) === page && !scope && filter === "All" &&
      !document.body.classList.contains("viewing")) window.scrollTo(0, 0);
  else navigate(i, scope);
  const title = $("main h1");
  title.tabIndex = -1;
  title.focus({preventScroll: true});
}
function navigate(i, scope = "All") {
  // Read before changing the sheet. Calling scrollTo even at the top
  // otherwise forces the new page to lay out midway through its entrance.
  const resetScroll = window.scrollY !== 0 || window.scrollX !== 0;
  page = Number(i);
  filter = scope;
  if (page === 3 && scope === "Critical") {
    category = "All";
    status = "Critical";
    selectedCell = "";
    residual = false;
  }
  render();
  if (resetScroll) window.scrollTo(0, 0);
}
// A shorter risk list can move the matrix out of view on a narrow screen.
function restoreRiskFocus(selector) {
  const button = $(selector);
  button?.focus({preventScroll: true});
  if (button?.matches(":focus-visible")) button.scrollIntoView({block: "nearest", inline: "nearest"});
}
document.addEventListener("change", (e) => {
  const { name, value } = e.target;
  if (e.target.dataset.pref) setPref(e.target.dataset.pref, value);
  if (name === "period") entryMonth = Number(value);
  if (name === "bridgeMonth") selectBridgeMonth(value);
  if (name === "navigation") navigate(pages.indexOf(value));
  if (name === "driver") {
    driver = value;
    observer?.disconnect();
    motion.plot($("#chart"), mountChart);
  }
  if (name === "category" || name === "status") {
    const focused = document.activeElement === e.target;
    selectedCell = "";
    if (name === "category") category = value;
    else status = value;
    render();
    if (focused) $("main select[name=" + name + "]")?.focus({preventScroll: true});
  }
});
// Titles cover mouse input. Keyboard users also need a visible label when
// the locked rail cannot reveal its captions. Keep it outside the clipped rail.
const railHint = document.createElement("div");
railHint.className = "railHint";
railHint.hidden = true;
railHint.setAttribute("aria-hidden", "true");
document.body.append(railHint);
function updateRailHint() {
  const focused = document.activeElement;
  const target = displayPref("sidebar") === "compact" && rail.contains(focused) &&
    focused.matches("button:focus-visible") && focused;
  railHint.hidden = !target;
  if (target) railHint.textContent = target.title;
}

// Keep the navigation column open until the pointer leaves, even after a page change.
// A clicked control can retain DOM focus. Only keyboard focus holds it open.
rail.onpointerenter = (event) => {
  if (event.pointerType === "touch" || displayPref("sidebar") !== "auto") return;
  railHovered = true;
  revealRail(true);
};
rail.onpointerleave = rail.onpointercancel = (event) => {
  if (event.pointerType === "touch" || displayPref("sidebar") !== "auto") return;
  railHovered = false;
  revealRail(!!rail.querySelector(":focus-visible"));
};
rail.addEventListener("focusin", (event) => {
  if (displayPref("sidebar") === "auto" && event.target.matches(":focus-visible")) revealRail(true);
  else updateRailHint();
});
rail.addEventListener("focusout", (event) => {
  railHint.hidden = true;
  if (!railHovered && !rail.contains(event.relatedTarget)) revealRail(false);
});
rail.onkeydown = (event) => {
  if (event.key === "Escape") railHint.hidden = true;
  if (!event.target.matches("[data-do=nav]")) return;
  const items = [...rail.querySelectorAll("[data-do=nav]")];
  const i = items.indexOf(event.target);
  const next = { ArrowUp: i - 1, ArrowDown: i + 1, Home: 0, End: items.length - 1 };
  if (!Object.hasOwn(next, event.key)) return;
  event.preventDefault();
  items[(next[event.key] + items.length) % items.length].focus();
};
matchMedia("(max-width: 1150px)").addEventListener("change", () => {
  railHovered = false;
  revealRail(false);
});
document.addEventListener("pointerdown", (event) => {
  if (rail.classList.contains("expanded") && !railPinned &&
      !event.target.closest("#rail, [data-do=toggleRail]")) revealRail(false);
});

document.addEventListener("click", (e) => {
  const b = e.target.closest("button[data-do]");
  if (!b) return;
  motion.command(b);
  const { do: cmd, arg } = b.dataset;
  switch (cmd) {
    case "cohort":
      editCohort(arg);
      break;
    case "forgetCohort":
      dialog(
        L("Clear assumptions?", "Удалить допущения?"),
        btn("clearCohort", L("Confirm", "Подтвердить"), arg),
      );
      break;
    case "clearCohort":
      run("clear_cohort", { channel: arg });
      break;
    case "actual":
      editActual(arg || $("[name=period]").value);
      break;
    case "checkpoint":
      dialog(
        L("Record review", "Зафиксировать проверку"),
        input("label", "", "text", true),
        "checkpoint",
      );
      break;
    case "forget":
    case "forgetVersion":
      dialog(
        L("Remove this record?", "Удалить запись?"),
        btn(
          cmd === "forget" ? "clearActual" : "removeVersion",
          L("Confirm", "Подтвердить"),
          arg,
        ),
      );
      break;
    case "clearActual":
      run("clear_actual", { month: arg });
      break;
    case "removeVersion":
      run("remove_checkpoint", { index: arg });
      break;
    case "basis":
      residual = arg === "residual";
      selectedCell = "";
      render();
      restoreRiskFocus("main [data-do=basis].active");
      break;
    case "cell": {
      const target = arg || selectedCell;
      selectedCell = selectedCell === arg ? "" : arg;
      render();
      restoreRiskFocus('.grid [data-arg="' + CSS.escape(target) + '"]');
      break;
    }
    case "tab":
      selectPlanTab(arg);
      break;
    case "search":
      openSearch();
      break;
    case "expand":
      expandChart();
      break;
    case "bridgeMonth": {
      selectBridgeMonth(arg);
      const period = $('[name="bridgeMonth"]');
      const heading = period.closest(".variance");
      if (heading.getBoundingClientRect().top <
          $("header").getBoundingClientRect().bottom) {
        heading.scrollIntoView({
          block: "start",
          behavior: reducedMotion.matches ? "instant" : "smooth",
        });
        period.focus({preventScroll: true});
      }
      break;
    }
    case "finding":
      if (b.closest(".register") && $(".inspector")?.clientWidth) {
        inspectFinding(b);
      } else {
        findingPanel(Number(arg));
      }
      break;
    case "close":
      modal.close();
      break;
    case "jump":
      modal.close();
      navigate(arg);
      break;
    case "toggleRail":
      // "Always open" is an explicit Settings choice, not the opposite of locking icons.
      setPref("sidebar", displayPref("sidebar") === "compact" ? "auto" : "compact");
      break;
    case "sectionMenu":
      dialog(L("Workspace sections", "Разделы проекта"), navigation(true));
      modal.classList.add("navigationSheet");
      break;
    case "settings":
      openSection(10);
      break;
    case "nav": {
      const fromSheet = !!b.closest(".sheetNav");
      if (!railHovered) revealRail(false);
      if (fromSheet) modal.close();
      openSection(arg, b.dataset.scope);
      break;
    }
    case "language":
      setPref("language", ru ? "en" : "ru");
      break;
    case "theme":
      setPref("theme", dark ? "light" : "dark");
      break;
    case "fx":
      currency();
      break;
    case "filter":
    case "case":
      // A repeated press must not discard the moving marker, scroll or selection.
      if (arg === (cmd === "filter" ? filter : chosen)) {
        b.focus({preventScroll: true});
        break;
      }
      if (cmd === "filter") {
        filter = arg;
        render();
      } else selectScenario(b);
      $("main .segment .active")?.focus({preventScroll: true});
      break;
    case "new":
    case "project":
    case "scenario":
      editor(cmd);
      if (arg === "limits") selectPlanTab("3");
      break;
    case "risk": {
      const r = state.risks[arg] || {};
      activeId = r.ID ?? null;
      dialog(
        L("Risk", "Риск"),
        input("ID", r.ID, "text", true) +
          input("Description", r.Description, "text", true) +
          '<div class="fields">' +
          choice("Category", state.categories, r.Category) +
          choice("Status", ["Open", "Monitoring", "Closed"], r.Status) +
          choice("Probability", [1, 2, 3, 4, 5], r.Probability) +
          choice("Impact", [1, 2, 3, 4, 5], r.Impact) +
          "</div>" +
          '<div class="fields">' +
          ["ResidualProbability", "ResidualImpact"]
            .map(
              (key) =>
                "<label>" +
                t(key) +
                select(
                  key,
                  ["", 1, 2, 3, 4, 5],
                  r[key] ?? "",
                  (v) => v || "—",
                ) +
                "</label>",
            )
            .join("") +
          "</div>" +
          input("Mitigation", r.Mitigation, "text", true) +
          input("Owner", r.Owner, "text", true) +
          '<div class="fields"><label>' +
          esc(t("Strategy")) +
          select("Strategy", ["", ...state.strategies], r.Strategy ?? "", (v) => v ? t(v) : "—") +
          "</label>" +
          input("ReviewDate", r.ReviewDate, "date") +
          input("Trigger", r.Trigger) +
          input("ControlEffectiveness", r.ControlEffectiveness, "number") +
          "</div><p>" +
          L(
            "Estimates only. These amounts do not affect the forecast.",
            "Это оценки. Суммы не влияют на прогноз.",
          ) + " · " + esc(state.project.currency) + '</p><div class="fields">' +
          input("MitigationCost", r.MitigationCost) +
          input("Exposure", r.Exposure) +
          "</div>",
        "risk",
        r.ID ? btn("delete", L("Remove", "Удалить")) : "",
      );
      const effectiveness = modal.querySelector('[name="ControlEffectiveness"]');
      effectiveness.min = 0;
      effectiveness.max = 100;
      break;
    }
    case "delete":
      dialog(
        L("Remove risk?", "Удалить риск?"),
        btn("remove", L("Confirm", "Подтвердить")),
      );
      break;
    case "remove":
      run("delete", { previous: activeId });
      break;
    case "task": {
      const a = state.actions[arg],
        f = state.issues.find((f) => f.ID === a.Related);
      activeId = a.Related;
      dialog(
        f.Description,
        "<p>" +
          esc(f.Action) +
          "</p>" +
          choice("Priority", ["Low", "Medium", "High", "Highest"], a.Priority) +
          choice("Status", ["To Do", "In Progress", "Done"], a.Status) +
          input("Assignee", a.Assignee) +
          input("Due", a.Due, "date") +
          input("Comment", a.Comment) +
          "<p>" +
          L(
            "Notes stay with the task and are excluded from reports and CSV. A changed finding resets its task.",
            "Заметка хранится с задачей и не входит в отчёты и CSV. Если замечание изменится, задача сбросится.",
          ) +
          "</p>" +
          (a.Updated ? line(t("Updated"), a.Updated) : "") +
          (a.Overdue ? line(t("Overdue"), a.Due, "", "loss") : ""),
        "task",
      );
      modal.querySelector('[name="Comment"]').maxLength = 500;
      break;
    }
    case "files":
      dialog(
        L("Project files", "Файлы проекта"),
        '<div class="files">' +
          btn("new", L("New project", "Новый проект"), "", "primary") +
          btn(
            "open",
            L("Open encrypted project", "Открыть зашифрованный проект"),
          ) +
          btn(
            "save",
            L("Save encrypted copy", "Сохранить зашифрованную копию"),
          ) +
          btn("import", L("Import JSON, CSV, XLSX", "Импорт JSON, CSV, XLSX")) +
          btn(
            "write",
            L("Project inputs · JSON", "Выгрузить данные · JSON"),
            "json",
          ) +
          btn("corporate", L("Templates, procedures and backups", "Шаблоны, регламенты и копии")) +
          btn("demo", L("Restore synthetic pilot", "Загрузить демопроект")) +
          btn("privacy", L("Privacy", "Конфиденциальность")) +
          "</div>",
      );
      break;
    case "save":
      dialog(
        L("Save encrypted copy", "Зашифрованная копия"),
        "<p>" +
          L(
            "Save the plan, actuals, scenarios, risks and review history with a unique password of at least 12 characters. The password cannot be recovered.",
            "Сохраните план, факт, сценарии, риски и историю проверки с уникальным паролем от 12 символов. Восстановить пароль невозможно.",
          ) +
          "</p>" +
          (state.restricted
            ? "<p>" + L(
              "Restricted mode: extracted text and document tasks stay in this session only.",
              "Ограниченный режим: текст документа и задачи по нему останутся только в текущем сеансе.",
            ) + "</p>"
            : state.brief
            ? '<label class="privacyOption"><input type="checkbox" name="includeDocument">' +
              '<span>' + L("Include extracted text and document tasks",
                "Включить извлечённый текст и задачи по документу") + '</span></label>'
            : "") +
          btn(
            "write",
            L("Choose location", "Выбрать файл"),
            "audit",
            "primary",
          ),
      );
      break;
    case "write":
      if (state.restricted && arg !== "audit") {
        dialog(
          L("Restricted mode", "Ограниченный режим"),
          "<p>" + L(
            "Unencrypted exports are disabled. You can save an encrypted project without document text or document tasks.",
            "Незашифрованный экспорт отключён. Можно сохранить зашифрованный проект без текста документа и задач по нему.",
          ) + "</p>" + btn("save", L("Save encrypted copy", "Сохранить зашифрованную копию"), "", "primary"),
        );
        break;
      }
      if (arg === "audit") run("write", {
        kind: arg,
        includeDocument: !!modal.querySelector("[name=includeDocument]:checked"),
      });
      else
        dialog(
          L("Unencrypted export", "Незашифрованный файл"),
          "<p>" +
            L(
              "Only save to approved storage. Check the contents before sharing.",
              "Сохраняйте только в разрешённой папке. Проверьте содержимое перед передачей.",
            ) +
            "</p>" +
            (arg === "jira"
              ? '<label class="privacyOption"><input type="checkbox" name="includeAssignees"><span>' +
                L("Include assignee identifiers, including email addresses",
                  "Включить идентификаторы исполнителей, в том числе email") +
                '</span></label>'
              : ["xlsx", "html"].includes(arg)
              ? '<label class="privacyOption"><input type="checkbox" name="includeAssignees"><span>' +
                L("Include task assignees and risk owners. Common email formats are masked.",
                  "Включить исполнителей и ответственных за риски. Адреса в распространённых форматах будут скрыты.") +
                '</span></label>'
              : "") +
            btn("export", L("Continue", "Продолжить"), arg, "primary"),
        );
      break;
    case "export":
      run("write", {
        kind: arg,
        includeAssignees: !!modal.querySelector("[name=includeAssignees]:checked"),
      });
      break;
    case "clear":
    case "brief":
      if (cmd === "brief" && !state.brief) {
        run("brief");
        break;
      }
      dialog(
        L("Replace document tasks?", "Сбросить задачи документа?"),
        "<p>" +
          L(
            "Assignments for document findings will be removed.",
            "Назначения по замечаниям документа будут удалены.",
          ) +
          "</p>" +
          btn("docgo", L("Continue", "Продолжить"), cmd),
      );
      break;
    case "docgo":
      if (arg === "clear") run("document", { name: "", text: "" });
      else run("brief");
      break;
    case "corporate":
    case "startTemplate":
    case "training":
    case "reviewRules":
    case "backup":
    case "restore":
    case "restrictSession":
    case "confirmBackup":
    case "confirmRestore":
    case "confirmRestriction":
      corporateAction(cmd, arg);
      break;
    case "privacy":
      dialog(
        L("Local processing", "Обработка на компьютере"),
        (state.restricted ? "<p>" + L(
          "Restricted mode is active. Only encrypted project copies are available.",
          "Включён ограниченный режим. Доступны только зашифрованные копии проекта.",
        ) + "</p>" : "") + "<p>" +
          L(
            "No server, account, analytics or cloud sync. Unsaved data lives in this session. Project copies (.audit) require a password. Reports, CSV and JSON are plain files. Remove sensitive data before use.",
            "Без сервера, аккаунта, аналитики и синхронизации. Несохранённые данные живут в текущем сеансе. Копии проекта (.audit) защищены паролем. Отчёты, CSV и JSON не зашифрованы. Перед работой обезличьте данные.",
          ) +
          "</p>" +
          (state.restricted ? "" : btn("restrictSession", L("Restrict this session", "Ограничить сеанс"))),
      );
      break;
    case "demo":
    case "open":
    case "import":
      run(cmd);
      break;
  }
});

document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && onLoad && !$("#operation").hidden && !$("#operation button").disabled && !modal.open) {
    event.preventDefault();
    $("#operation button").click();
    return;
  }
  if (event.key === "Escape" && rail.classList.contains("expanded") &&
      !railPinned && !modal.open && !document.body.classList.contains("viewing")) {
    if (rail.contains(document.activeElement)) $('[data-do="toggleRail"]').focus();
    revealRail(false);
  }
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
    event.preventDefault();
    if (modal.open) return;
    openSearch();
  }
});
function openSearch() {
  const entries = [
    ...pages.map((name, i) => ["jump", t(name), i]),
    ...state.issues.map((f, i) => ["finding", f.ID + " · " + f.Description, i]),
    ...state.risks.map((r, i) => ["risk", r.ID + " · " + state.riskFields[r.ID].Description, i]),
    ...state.actions.map((a, i) => [
      "task",
      a.Summary + " · " + (a.Assignee || t(a.Status)),
      i,
    ]),
  ];
  dialog(
    L("Search workspace", "Поиск по проекту"),
    '<input id="jump" autocomplete="off" placeholder="' +
      L("Pages, findings, risks, tasks", "Разделы, замечания, риски, задачи") +
      '"><div class="files"></div>',
  );
  modal.classList.add("searchPanel");
  const search = $("#jump");
  search.focus();
  search.oninput = () => {
    const query = search.value.trim().toLowerCase();
    const matches = entries
      .filter(([, text]) => text.toLowerCase().includes(query))
      .slice(0, 40);
    $("dialog .files").innerHTML =
      matches.map(([cmd, label, i]) => btn(cmd, label, i)).join("") || empty();
  };
  search.oninput();
  search.onkeydown = (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      $("dialog .files button")?.click();
    }
  };
}

function scenarioFields(model) {
  const split = model.consumer_units != null;
  const body = Object.entries(model)
    .filter(([k]) => split || !k.startsWith("consumer_"))
    .map(([k, v]) => {
      const heading =
        k === "consumer_units"
          ? "<h3>" +
            L(
              "B2C · blank terms inherit B2B",
              "B2C · пустые условия наследуются от B2B",
            ) +
            "</h3>"
          : "";
      return heading + input(k, v);
    })
    .join("");
  return (
    (split
      ? "<p>" +
        L("Initial units refer to B2B.", "Начальные продажи относятся к B2B.") +
        "</p>"
      : "") +
    '<div class="fields">' +
    body +
    "</div>"
  );
}

function planFields(model) {
  const sections = [
    [
      L("Profile", "Профиль"),
      [
        ["name", "industry", "stage", "model", "targets", "months"],
        [
          L("Financing", "Финансирование"),
          "currency",
          "funding",
          "budget",
          "investment",
        ],
      ],
    ],
    [
      L("Model", "Модель"),
      [
        ["b2b", "b2c", "price", "variable", "growth"],
        [
          L(
            "B2C · blank terms inherit B2B",
            "B2C · пустые условия наследуются от B2B",
          ),
          "consumer_price",
          "consumer_variable",
          "consumer_growth",
        ],
        [
          L("Monthly costs", "Ежемесячные расходы"),
          "payroll",
          "overhead",
          "marketing",
        ],
      ],
    ],
    [
      L("Statements", "Сверка"),
      [
        [
          L("Month one · optional", "Первый месяц · необязательно"),
          "business_sales",
          "consumer_sales",
          "revenue",
          "expenses",
          "margin",
        ],
        [
          L("Ledger · optional", "Реестр · необязательно"),
          "ledger_total",
          "invoice_a",
          "amount_a",
          "invoice_b",
          "amount_b",
        ],
      ],
    ],
    [
      L("Rules", "Правила"),
      [
        [
          L("Review thresholds", "Пороги проверки"),
          "growth_limit",
          "variance_limit",
          "budget_tolerance",
          "runway_min",
          "margin_drop_limit",
        ],
        [
          L("Investment analysis", "Оценка инвестиций"),
          "discount_rate",
          "stress_step",
        ],
      ],
    ],
  ];
  const tabs = sections
    .map(([title], i) => btn("tab", title, i, i === 0 ? "active" : ""))
    .join("");
  const pages = sections
    .map(([, groups], i) => {
      const body = groups
        .flat()
        .map((k) => {
          if (!Object.hasOwn(model, k)) return "<h3>" + esc(k) + "</h3>";
          if (k === "currency") return choice(k, state.codes, model[k]);
          return input(k, model[k]);
        })
        .join("");
      const hint =
        i === 3
          ? "<p>" +
            L(
              "Budget tolerance only changes alerts. Runway: 0 to disable or whole months within the plan. Leave margin blank to disable the check against actuals; 0 flags any drop.",
              "Допуск не меняет бюджет. Запас денег: 0 отключает проверку, иначе укажите целые месяцы в пределах плана. Для маржи пустое поле отключает проверку, а 0 отмечает любое снижение к плану.",
            ) +
            "</p><p>" +
            L(
              "Leave the discount rate empty to omit NPV. Use a sensitivity step above 0 and up to 100%.",
              "Оставьте ставку пустой, чтобы не считать NPV. Шаг чувствительности больше 0 и до 100%.",
            ) +
            "</p>"
          : "";
      return (
        '<div data-section="' +
        i +
        '" ' +
        (i === 0 ? "" : "hidden") +
        '><div class="fields">' +
        body +
        "</div>" +
        hint +
        "</div>"
      );
    })
    .join("");
  return '<div class="segment planTabs">' + tabs + "</div>" + pages;
}
function selectPlanTab(value) {
  modal
    .querySelectorAll("[data-section]")
    .forEach((node) => (node.hidden = node.dataset.section !== value));
  modal
    .querySelectorAll("[data-do=tab]")
    .forEach((node) =>
      node.classList.toggle("active", node.dataset.arg === value),
    );
  modal.querySelector(".editorFlow").scrollTop = 0;
}
