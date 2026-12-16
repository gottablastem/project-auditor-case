function line(name, value, description = "", tone = "") {
  return (
    '<div class="row"><div>' +
    esc(name) +
    "<small>" +
    esc(description) +
    '</small></div><strong class="' +
    tone +
    '">' +
    esc(value) +
    "</strong></div>"
  );
}
function metrics() {
  const { Revenue, Operating, Flow } = state.summary;
  // Read every monetary value from the model. The printed signs explain
  // the arithmetic, but rounded display amounts must never be summed here.
  const entries = [
    ["Revenue", Revenue, ""],
    ["Expenses", state.summary.Expenses, "−"],
    ["Operating", Operating, "="],
    ["investment", state.amounts.investment, "−"],
  ];
  const rows = entries.map(([key, value, operator]) => {
    const label = key === "investment" ? L("Initial investment", "Начальные вложения") : t(key);
    return '<div data-key="' + key + '"><dt title="' + esc(t(key)) +
      '"><span aria-hidden="true">' + operator + '</span>' + esc(label) +
      '<i class="track" aria-hidden="true"><i class="move"></i></i></dt>' +
      '<dd class="' + (Number(value) < 0 ? "loss" : "") + '">' +
      esc(money(value)) + "</dd></div>";
  });
  return (
    '<section class="statement"><dl class="metrics">' +
    '<div data-key="Flow"><dt class="lineTitle">' + esc(t("Flow")) + '<small>' +
    L("Plan", "План") + ' · ' + esc(state.rate.target) + '</small></dt>' +
    '<dd class="' + (Number(Flow) < 0 ? "loss" : "") + '">' + esc(money(Flow)) + '</dd></div>' +
    '<div class="flowNote"><dt>' + L("Closing balance", "Остаток к концу периода") + '</dt><dd>' +
    esc(money(state.months.at(-1).Cash)) + "</dd></div>" + rows.join("") + "</dl></section>"
  );
}

function budgetSummary() {
  const over = state.issues.findIndex((f) => f.ID === "CTL-over_budget");
  const delta = Number(state.variance);
  const amount = over >= 0 ? state.issues[over].Deviation : Math.abs(delta);
  const label = over >= 0 || delta > 0
    ? L("Over budget", "Сверх бюджета")
    : L("Remaining budget", "Остаток бюджета");
  return (
    '<section class="budgetLine"><div class="sectionTitle"><h2>' +
    L("Budget check", "Сверка бюджета") + '</h2>' +
    (over >= 0
      ? '<button class="budget over" data-do="finding" data-arg="' + over + '">' +
        L("Check calculation", "Проверить расчёт") + "</button>"
      : delta > 0 ? "<span>" + L("Within tolerance", "В пределах допуска") + "</span>" : "") +
    "</div>" +
    '<dl><div><dt>' + L("Operating budget", "Бюджет расходов") + '</dt><dd>' +
    esc(money(state.amounts.budget)) + '</dd></div><div><dt>' +
    L("Planned costs", "План расходов") + '</dt><dd>' + esc(money(state.summary.Expenses)) +
    '</dd></div><div><dt>' + label + '</dt><dd class="' + (over >= 0 ? "loss" : "") + '">' +
    esc(money(amount)) + "</dd></div></dl></section>"
  );
}

function criticalRisk(r) {
  return r.Score >= 20 && r.Status !== "Closed";
}

function reviewBlock() {
  const count = state.issues.filter((f) => f.Assessment === t("Confirmed")).length;
  const risks = state.risks.filter(criticalRisk);
  const tasks = state.actions.filter((a) => a.Status !== "Done");
  const link = (index, label, value, scope, tone = "") =>
    '<button class="reviewLink" data-do="nav" data-arg="' + index +
    '" data-scope="' + scope + '"><span>' + esc(label) +
    '</span><strong class="' + tone + '">' + value + "</strong>" +
    glyph("arrow") + "</button>";
  return (
    '<section class="review"><div class="sectionTitle"><h2>' +
    L("Review summary", "Итоги проверки") + '</h2></div>' +
    link(1, L("Confirmed findings", "Подтверждённые замечания"), count, "Confirmed") +
    link(3, t("Critical risks"), risks.length, "Critical", risks.length ? "loss" : "") +
    link(5, L("Open tasks", "Открытые задачи"), tasks.length, "Open") +
    "</section>"
  );
}

function overview() {
  const p = state;
  return (
    '<div class="brief">' + metrics() +
    '<div class="forecast"><section id="chart"></section></div>' +
    budgetSummary() + reviewBlock() + '</div>' +
    '<section class="periods"><div class="sectionTitle"><h2>' +
    t("Plan vs actual") +
    "</h2>" +
    btn("nav", L("All months", "Все месяцы"), 7) +
    "</div>" +
    (p.comparisons.length
      ? comparisonTable(p.comparisons.slice(-3), true)
      : "<p>" +
        L("No reported months yet.", "Пока нет фактических данных.") +
        "</p>" +
        btn("nav", L("Enter actuals", "Внести факт"), 7)) +
    '</section><details class="context"><summary>' +
    L("Project details", "Параметры проекта") +
    '</summary><div class="facts">' +
    line(t("funding"), money(p.amounts.funding)) +
    line(t("investment"), money(p.amounts.investment)) +
    line(t("budget"), money(p.amounts.budget)) +
    line(t("Cash"), money(p.months.at(-1).Cash)) +
    line(t("Payback"), p.summary.Payback ?? "N/A") +
    "</div><p>" +
    esc([p.projectFields.industry, p.projectFields.stage, p.projectFields.model, p.projectFields.targets]
      .filter(Boolean).join(" · ")) +
    "</p></details>"
  );
}
function tableCell(key, value) {
  if (value == null) return "N/A";
  if (key === "Month") return monthNumber(value);
  if (typeof value !== "number" &&
      !(typeof value === "string" && /^-?\d+(\.\d+)?$/.test(value))) return value;
  return state.moneyFields.includes(key) ? money(value) : number(value, Math.max(2, state.digits));
}
function tableRows(rows, keys, emphasize) {
  return rows.map((r) =>
    (emphasize?.(r) ? '<tr class="subtotal">' : "<tr>") +
    keys.map((k) => "<td>" + esc(tableCell(k, r[k])) + "</td>").join("") +
    "</tr>",
  ).join("");
}
function table(rows, emphasize) {
  if (!rows.length) return empty();
  const keys = Object.keys(rows[0]);
  return (
    '<div class="table"><table><thead><tr>' +
    keys.map((k) => "<th>" + esc(t(k)) + "</th>").join("") +
    "</tr></thead><tbody>" + tableRows(rows, keys, emphasize) +
    "</tbody></table></div>"
  );
}
function empty() {
  return (
    '<p class="empty">' +
    L("No matching entries", "Нет записей по этому фильтру") +
    "</p>"
  );
}
function group(key, options, current) {
  return (
    '<div class="segment">' +
    options
      .map((k) => btn(key, t(k), k, k === current ? "active" : ""))
      .join("") +
    "</div>"
  );
}
function findingValue(f, k) {
  if (f[k] == null) return "—";
  if (f.ID === "CTL-short_runway") return number(f[k], 0) + L(" mo.", " мес.");
  if (f.Unit.startsWith("%"))
    return number(f[k]) + (k === "Deviation" ? L(" pp", " п. п.") : "%");
  return f.Unit === state.rate.target ? money(f[k]) : f[k];
}
function issueList(rows) {
  if (!rows.length) return empty();
  const columns = ["Actual", "Expected", "Deviation"];
  return (
    '<section class="ledger"><div class="ledgerHead" aria-hidden="true">' +
    ["Description", ...columns].map((k) => "<span>" + esc(t(k)) + "</span>").join("") +
    "</div>" +
    rows.map((f) => {
      const values = columns.map((k) => {
        const sign = k === "Deviation" && Number(f[k]) > 0 ? "+" : "";
        return '<span class="amount"><small>' + esc(t(k)) + "</small>" +
          sign + esc(findingValue(f, k)) + "</span>";
      }).join("");
      return (
        '<button class="ledgerRow" data-do="finding" data-arg="' +
        state.issues.indexOf(f) + '" title="' + esc(f.ID) + '">' +
        '<span class="subject">' + esc(f.Description) +
        '<small>' + esc(f.Category) + " · " + esc(f.Severity) + L(" priority", " приоритет") +
        '</small></span>' +
        values + glyph("arrow") + "</button>"
      );
    }).join("") + "</section>"
  );
}
function findings(rows) {
  return (
    rows
      .map((f) => {
        const val = (k) => findingValue(f, k);
        return (
          '<details class="finding" ' +
          (rows.length === 1 ? "open" : "") +
          '><summary><span class="' +
          (f.Severity === t("High") ? "loss" : "warn") +
          '">' +
          esc(f.Severity) +
          '</span><span class="findingTitle">' +
          esc(f.Description) + "</span>" +
          (f.Deviation != null
            ? '<b class="delta">' +
              esc((Number(f.Deviation) > 0 ? "+" : "") + val("Deviation")) +
              "</b>"
            : "") +
          '</summary><div class="detail"><p>' +
          esc(f.Assessment + " · " + f.ID + " · " + f.Source) +
          '</p><div class="facts">' +
          ["Actual", "Expected", "Deviation"]
            .map((k) => line(t(k), val(k)))
            .join("") +
          "</div><p>" +
          esc(t("Impact") + " · " + f.Impact) +
          "</p>" +
          esc(f.Action) +
          "</div></details>"
        );
      })
      .join("") || empty()
  );
}
function audit() {
  const entries = state.issues.filter((f) => !f.ID.startsWith("DOC-"));
  const matches = (scope) => entries.filter(
    (f) => scope === "All" || f.Assessment === t(scope),
  );
  const options = ["All", "Confirmed", "Manual Review Required"];
  if (matches("Information").length) options.push("Information");
  if (!options.includes(filter)) filter = "All";
  const rows = matches(filter);
  const filters = options.map((k) => {
    const name = k === "All" ? t(k) : k === "Confirmed"
      ? L("Confirmed", "Подтверждённые")
      : k === "Manual Review Required" ? L("Needs review", "На проверку") : t(k);
    const label = name + "  " + matches(k).length;
    return btn("filter", label, k, k === filter ? "active" : "");
  }).join("");
  return (
    '<div class="auditBench"><section class="register"><div class="segment">' +
    filters + '</div>' + issueList(rows) + '<p class="formula">' +
    L(
      "Deviation = submitted or actual value minus expected value.",
      "Отклонение = указанное или фактическое значение минус ожидаемое.",
    ) +
    "</p></section>" +
    (rows.length ? '<aside class="inspector" aria-live="polite"></aside>' : "") +
    "</div><details><summary>" + t("Monthly plan") +
    "</summary>" + table(state.months) + "</details>"
  );
}
// Keep every localized title on the same grid track. Only the current title
// is visible and announced, but the controls always fit the longest case.
function scenarioLabel(prefix) {
  return Object.keys(state.models).map((name) =>
    '<span data-case-label="' + esc(name) + '"' +
    (name === chosen ? "" : ' aria-hidden="true"') + '>' +
    esc(prefix + " · " + t(name)) + "</span>",
  ).join("");
}

function markScenario() {
  const index = Object.keys(state.models).indexOf(chosen);
  for (const selector of ["#chart .legend span", "#chart .trend", ".scenarioSheet + .table th:not(:first-child)"]) {
    document.querySelectorAll(selector).forEach((item, i) =>
      item.classList.toggle("currentCase", i === index));
  }
}

function selectScenario(button) {
  const layout = motion.measure();
  chosen = button.dataset.arg;
  const model = state.models[chosen];
  for (const tab of document.querySelectorAll("main [data-do=case]")) {
    tab.classList.toggle("active", tab === button);
    tab.setAttribute("aria-pressed", tab === button);
  }
  for (const label of document.querySelectorAll("[data-case-label]")) {
    if (label.dataset.caseLabel === chosen) label.removeAttribute("aria-hidden");
    else label.setAttribute("aria-hidden", "true");
  }
  markScenario();
  $("#caseImpact").innerHTML = sensitivityBars(model);
  // Don't format a hidden multi-year forecast on every click. Opening the
  // disclosure consumes only the latest case, preserving the table headers.
  const monthly = $("main details");
  const summary = monthly.querySelector("summary");
  function fillMonths() {
    summary.onclick = monthly.ontoggle = null;
    monthly.querySelector("[aria-sort]")?.removeAttribute("aria-sort");
    monthly.querySelector("tbody").innerHTML = tableRows(model.months, Object.keys(model.months[0]));
  }
  if (monthly.open) fillMonths();
  else {
    // A native click (including keyboard activation) runs before the first
    // open frame. The later toggle also covers programmatic disclosure.
    summary.onclick = fillMonths;
    monthly.ontoggle = () => {
      if (monthly.open && monthly.isConnected) fillMonths();
    };
  }
  motion.render(layout);
}
function scenarios() {
  const models = state.models,
    m = models[chosen];
  return (
    '<div class="sectionbar">' +
    select(
      "driver",
      ["Cash", "Flow", "Operating", "Expenses", "Revenue", "Gross"],
      driver,
    ) +
    group("case", Object.keys(models), chosen) +
    '<button type="button" class="primary" data-do="scenario">' +
    scenarioLabel(L("Edit", "Изменить")) + "</button>" +
    '</div><div class="scenarioSheet"><section id="chart"></section>' +
    '<section>' + sensitivityPanel(m) + '</section></div>' +
    table(
      Object.keys(m.summary).map((k) =>
        Object.fromEntries([
          ["Indicator", t(k)],
          ...Object.entries(models).map(([name, v]) => [name, state.moneyFields.includes(k) ? money(v.summary[k]) : v.summary[k]]),
        ]),
      ),
    ) +
    "<details><summary>" +
    t("Monthly plan") +
    "</summary>" +
    table(m.months) +
    "</details>"
  );
}
let selectedCell = "",
  residual = false;
function risks() {
  const filtered = state.risks.filter(
    (r) =>
      (category === "All" || r.Category === category) &&
      (status === "All" ||
        status === r.Status ||
        (status === "Critical" && criticalRisk(r)) ||
        (status === "Active" && r.Status !== "Closed")),
  );
  const coordinates = (r) =>
    residual
      ? [r.ResidualProbability, r.ResidualImpact]
      : [r.Probability, r.Impact];
  const visible = filtered.filter(
    (r) => !selectedCell || coordinates(r).join("-") === selectedCell,
  );
  if (residual)
    visible.sort((a, b) => (b.Residual ?? 0) - (a.Residual ?? 0));
  const score = (r) => residual ? r.Residual : r.Score;
  let grid = "";
  for (let y = 5; y; y--) {
    grid += "<small>" + y + "</small>";
    for (let x = 1; x <= 5; x++) {
      const n = filtered.filter(
        (r) => coordinates(r).join("-") === y + "-" + x,
      ).length;
      const id = y + "-" + x;
      const title =
        t("Probability") +
        " " +
        y +
        " · " +
        t("Impact") +
        " " +
        x +
        " · " +
        t("Score") +
        " " +
        x * y;
      grid +=
        '<button data-do="cell" data-arg="' +
        id +
        '" class="level' +
        [6, 12, 20].filter((v) => x * y >= v).length +
        '" title="' +
        title +
        '" aria-label="' +
        title +
        " · " +
        n +
        '" aria-pressed="' +
        (selectedCell === id) +
        '" ' +
        (n ? "" : "disabled") +
        ">" +
        (n || "") +
        "</button>";
    }
  }
  return (
    '<div class="sectionbar">' +
    select("category", ["All", ...state.categories], category, (k) =>
      k === "All" ? L("All categories", "Все категории") : t(k),
    ) +
    select(
      "status",
      ["Active", "Critical", "All", "Open", "Monitoring", "Closed"],
      status,
      (k) => k === "Critical" ? t("Critical risks") : t(k),
    ) +
    btn("risk", L("Add risk", "Добавить риск"), "", "primary") +
    '</div><div class="split"><section class="riskItems"><h2>' +
    L("Risks in view", "Риски в выборке") + " · " + visible.length + "</h2>" +
    (selectedCell
      ? btn("cell", L("Clear cell filter", "Сбросить фильтр ячейки"))
      : "") +
    (visible
      .map(
        (r) =>
          '<button class="item" data-do="risk" data-arg="' +
          state.risks.indexOf(r) +
          '"><strong class="' +
          (score(r) >= 20 ? "loss" : "") +
          '">' +
          (score(r) ?? "—") +
          "</strong><div>" +
          esc(state.riskFields[r.ID].Description) +
          "<small>" +
          esc(
            r.ID +
              " · " +
              t(r.Category) +
              " · " +
              state.riskFields[r.ID].Owner +
              " · " +
              t(r.Status) +
              (r.Strategy ? " · " + t(r.Strategy) : "") +
              (r.ReviewDate ? " · " + t("ReviewDate") + ": " + r.ReviewDate : "") +
              (residual
                ? " · " + L("Initial", "До мер") + " " + r.Score
                : r.Residual != null
                ? " · " + t("Residual") + " " + r.Residual
                : ""),
          ) +
          "</small></div><span>" +
          esc(t(residual ? (r.ResidualPriority ?? "Not checked") : r.Priority)) +
          "</span></button>",
      )
      .join("") || empty()) +
    '</section><section class="panel"><h2>' +
    L("Risk matrix", "Матрица рисков") +
    '</h2><div class="sectionbar">' +
    btn("basis", L("Initial", "До мер"), "initial", !residual ? "active" : "") +
    btn(
      "basis",
      L("Residual", "После мер"),
      "residual",
      residual ? "active" : "",
    ) +
    '</div><div class="grid">' +
    grid +
    "<i></i>" +
    [1, 2, 3, 4, 5].map((x) => "<small>" + x + "</small>").join("") +
    "</div><p>" +
    L(
      "Rows: probability. Columns: impact. Scores are estimates.",
      "Строки — вероятность, столбцы — влияние. Оценки экспертные.",
    ) +
    "</p>" +
    (residual
      ? "<p>" +
        L("Unassessed", "Нет оценки") +
        " · " +
        filtered.filter((r) => r.Residual == null).length +
        "</p>"
      : "") +
    "</section></div>"
  );
}
function documents() {
  return (
    '<div class="sectionbar documentTools">' +
    btn(
      "brief",
      L("Select PDF, DOCX or TXT", "Выбрать PDF, DOCX или TXT"),
      "",
      "primary",
    ) +
    (state.brief ? btn("clear", L("Remove document", "Убрать документ")) : "") +
    "</div><p>" +
    L(
      "Up to 5 MB. English and Russian keywords. Verify all matches manually.",
      "До 5 МБ. Поиск по ключевым словам на русском и английском. Проверьте результаты вручную.",
    ) +
    "</p>" +
    (state.brief
      ? '<div class="documentSpread"><section class="documentFindings"><h2>' +
        esc(state.brief) +
        "</h2>" +
        findings(state.issues.filter((f) => f.ID.startsWith("DOC-"))) +
        '</section><section class="documentCoverage"><h2>' +
        L("Section coverage", "Полнота документа") +
        " · " +
        Object.values(state.sections).filter(Boolean).length +
        "/7</h2>" +
        Object.entries(state.sections)
          .map(([k, v]) =>
            line(
              t(k),
              v ? L("Detected", "Найден") : L("Check", "Проверить"),
              "",
              v ? "" : "warn",
            ),
          )
          .join("") + "</section></div>"
      : "")
  );
}
function inactiveAssignments() {
  const saved = state.inactiveAssignments;
  if (!saved.length) return "";
  return '<details class="inactiveAssignments"><summary>' +
    L("Inactive assignments", "Неактивные назначения") + " · " + saved.length +
    '</summary><div class="detail"><p>' +
    L("Last assignment per removed check. Read-only and excluded from reports.",
      "Последнее назначение по каждому снятому замечанию. Только для чтения, в отчёты не входит.") +
    "</p>" + saved.map((a) =>
      "<p><b>" + esc(a.Related) + "</b> · " + esc(t(a.Status)) + " · " + esc(t(a.Priority)) +
      (a.Assignee ? "<br>" + esc(t("Assignee") + ": " + a.Assignee) : "") +
      (a.Due ? "<br>" + esc(t("Due") + ": " + a.Due) : "") +
      (a.Comment ? "<br>" + esc(t("Comment") + ": " + a.Comment) : "") + "</p>"
    ).join("") + "</div></details>";
}
function actions() {
  const done = state.actions.filter((r) => r.Status === "Done").length;
  const rows = state.actions.map((a, i) => {
    const match = filter === "All" || (filter === "Overdue" ? a.Overdue :
      (a.Status === "Done") === (filter === "Done"));
    if (!match) return "";
    const title = a.Summary.split(" · ").slice(0, -1).join(" · ");
    const tone = a.Overdue ? "loss" : a.Status === "Done" ? "positive"
      : a.Status === "In Progress" ? "warn" : "";
    const cell = (key, value) =>
      '<div><small>' + esc(t(key)) + '</small>' + esc(value || "—") + '</div>';
    return (
      '<button class="item" data-do="task" data-arg="' + i + '">' +
      '<div>' + esc(title) + '<small>' + esc(a.Related) + '</small></div>' +
      cell("Priority", t(a.Priority)) + cell("Assignee", a.Assignee) +
      cell("Due", a.Due) + '<span class="badge ' + tone + '">' +
      esc(t(a.Status)) + (a.Overdue ? " · " + esc(t("Overdue")) : "") +
      "</span></button>"
    );
  }).join("");
  return (
    '<div class="sectionbar">' +
    group("filter", ["All", "Open", "Overdue", "Done"], filter) +
    btn("write", "Jira CSV", "jira") +
    '</div><div class="taskProgress"><progress max="' + (state.actions.length || 1) +
    '" value="' + done + '" aria-label="' + L("Completed", "Выполнено") + '"></progress>' +
    L("Completed", "Выполнено") + " · " + done + " / " + state.actions.length + "</div>" +
    (rows ? '<section class="taskSheet"><div class="taskHead" aria-hidden="true">' +
      ["Summary", "Priority", "Assignee", "Due", "Status"]
        .map((key) => "<div>" + esc(t(key)) + "</div>").join("") +
      "</div>" + rows + "</section>" : empty()) + inactiveAssignments()
  );
}
function reports() {
  const formats = [
    [
      "pdf",
      L("Decision brief", "Сводка для руководителя"),
      L(
        "One page with cash flow, budget and four priority actions",
        "Одна страница с прогнозом потока, бюджетом и четырьмя приоритетными задачами",
      ),
    ],
    [
      "xlsx",
      L("Analysis workbook", "Аналитическая книга"),
      L(
        "Financial model, actuals, scenarios and registers",
        "Финансовая модель, факт, сценарии и реестры",
      ),
    ],
    [
      "html",
      L("Executive review", "Управленческий отчёт"),
      L(
        "For viewing in a browser or printing",
        "Для просмотра в браузере и печати",
      ),
    ],
    [
      "csv",
      t("Findings"),
      L(
        "Evidence, deviations and recommendations",
        "Источники, отклонения и рекомендации",
      ),
    ],
    [
      "jira",
      L("Jira import", "Импорт в Jira"),
      L(
        "Tasks; assignees are optional",
        "Задачи, исполнители по выбору",
      ),
    ],
  ];
  return (
    '<div class="reportDesk"><section><h2>' +
    L("Export format", "Формат выгрузки") + '</h2><div class="exports">' +
    formats
      .map(
        ([kind, name, description]) =>
          '<button data-do="write" data-arg="' +
          kind +
          '"><b>' +
          kind.toUpperCase() +
          "</b><span>" +
          esc(name) +
          "<small>" +
          esc(description) +
          "</small></span>" +
          glyph("download") +
          "</button>",
      )
      .join("") +
    "</div><p>" +
    L(
      "Exports are unencrypted. Store them in an approved location.",
      "Выгрузки не зашифрованы. Выберите разрешённое место хранения.",
    ) +
    '</p></section><section class="exportAudit"><h2>' +
    t("Findings") + " · " + state.issues.length +
    "</h2>" + issueList(state.issues) + "</section></div>"
  );
}
