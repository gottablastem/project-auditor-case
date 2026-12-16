let bridgeMonth = null;
let entryMonth = null;

function comparisonTable(rows, compact = false) {
  const change = (value, reverse = false) => {
    const n = Number(value);
    const tone = n === 0 ? "" : n > 0 !== reverse ? "positive" : "loss";
    return (
      '<td class="' +
      tone +
      '">' +
      esc((n > 0 ? "+" : "") + money(value)) +
      "</td>"
    );
  };
  return (
    '<div class="table"><table><thead><tr>' +
    [
      "Month",
      "PlannedSales",
      "ActualSales",
      "SalesDelta",
      ...(compact ? [] : ["ActualCost", "CostDelta"]),
      "ProfitDelta",
    ]
      .map((k) => "<th>" + esc(t(k)) + "</th>")
      .join("") +
    "<th></th></tr></thead><tbody>" +
    rows
      .map(
        (r) =>
          "<tr><td>" +
          (compact
            ? monthNumber(r.Month)
            : '<button type="button" class="monthLink" data-do="bridgeMonth" data-arg="' +
              r.Month + '" aria-controls="bridge" aria-pressed="' +
              (bridgeMonth === r.Month) + '" aria-label="' +
              L("Show profit variance for month ", "Показать отклонение прибыли за месяц ") +
              r.Month + '">' + monthNumber(r.Month) + "</button>") +
          "</td><td>" +
          money(r.PlannedSales) +
          "</td><td>" +
          money(r.ActualSales) +
          "</td>" +
          change(r.SalesDelta) +
          (compact ? "" : "<td>") +
          (compact
            ? ""
            : money(r.ActualCost) + "</td>" + change(r.CostDelta, true)) +
          change(r.ProfitDelta) +
          "<td>" +
          (compact
            ? '<button data-do="actual" data-arg="' +
              r.Month +
              '" aria-label="' +
              L("Edit", "Изменить") +
              '">' +
              glyph("edit") +
              "</button>"
            : btn("actual", L("Edit", "Изменить"), r.Month)) +
          "</td></tr>",
      )
      .join("") +
    "</tbody></table></div>"
  );
}
function monthField(name, options, value, title) {
  return '<label class="periodField"><span>' + esc(title) + '</span>' +
    select(name, options, value, monthNumber, title) + '</label>';
}

function performanceView() {
  const missing = state.months
    .map((m) => m.Month)
    .filter((m) => !state.actuals[m]);
  const rows = state.comparisons;
  if (!missing.includes(entryMonth)) entryMonth = missing[0] ?? null;
  if (!rows.some((r) => r.Month === bridgeMonth)) {
    bridgeMonth = rows.at(-1)?.Month ?? null;
  }
  return (
    (missing.length
      ? '<div class="sectionbar actualEntry">' +
        monthField("period", missing, entryMonth, L("Entry month", "Месяц ввода")) +
        btn("actual", L("Enter actuals", "Внести факт"), "", "primary") + "</div>"
      : "") +
    "<p>" +
    L(
      "Only reported months are compared. Alert for revenue shortfall or expense overrun above ",
      "Сравниваем только заполненные месяцы. Порог недобора выручки или перерасхода — ",
    ) +
    number(state.project.variance_limit) +
    "%.</p>" +
    (rows.length
      ? profitView(rows) +
        '<h2 class="comparisonHeading">' +
        L("Monthly comparison", "Сравнение по месяцам") +
        "</h2>" + comparisonTable(rows) +
        "<h2>" +
        L("Revenue drivers", "Причины отклонения выручки") +
        "</h2>" +
        table(
          rows.map(
            ({ Month, VolumeEffect, PriceEffect, SalesDelta, SalesPct }) => ({
              Month,
              VolumeEffect,
              PriceEffect,
              SalesDelta,
              SalesPct,
            }),
          ),
        ) +
        "<h2>" +
        L("Operating profit", "Операционная прибыль") +
        "</h2>" +
        table(
          rows.map(
            ({
              Month,
              PlannedCost,
              ActualCost,
              CostPct,
              PlannedProfit,
              ActualProfit,
              ProfitDelta,
            }) => ({
              Month,
              PlannedCost,
              ActualCost,
              CostPct,
              PlannedProfit,
              ActualProfit,
              ProfitDelta,
            }),
          ),
        ) +
        (state.project.margin_drop_limit == null
          ? ""
          : "<h2>" + L("Operating margin", "Операционная маржа") + "</h2><p>" +
            L("Alert for a drop from plan above ", "Порог снижения к плану: ") +
            number(state.project.margin_drop_limit) +
            L(" pp. Both revenues must be positive.", " п. п. Выручка по плану и факту должна быть положительной.") +
            "</p>" +
            table(
              rows.map(({Month, PlannedMargin, ActualMargin, MarginDelta}) =>
                ({Month, PlannedMargin, ActualMargin, MarginDelta})),
            ))
      : "<p>" +
        L(
          "Enter a month to compare results.",
          "Введите данные за первый отчётный месяц.",
        ) +
        "</p>")
  );
}
function editActual(month) {
  activeId = month;
  const data = state.actuals[month] || {};
  dialog(
    L("Actuals · Month ", "Факт · Месяц ") +
      month +
      " · " +
      state.project.currency,
    '<div class="fields">' +
      ["b2b", "b2c", "price", "consumer_price", "expenses"]
        .map((k) => input(k, data[k], "text", true))
        .join("") +
      "</div>",
    "actual",
    state.actuals[month]
      ? btn("forget", L("Remove month", "Удалить месяц"), month)
      : "",
  );
}
function reviewLabel(index) {
  const row = state.history[state.history.length - index - 1];
  return row ? (index + 1) + " · " + row.Version + " · " + row.Recorded
    : L("Current review", "Текущая проверка");
}
function reviewField(name, choices, selected) {
  return t(name) + select(name, choices, selected, reviewLabel) +
    '<small data-review-selection="' + name + '">' + esc(reviewLabel(selected)) + '</small>';
}
function reviewTarget(earlier) {
  const latest = state.history.length;
  const choices = Array.from({ length: latest - earlier }, (_, i) => latest - i);
  return reviewField("CompareTo", choices, latest);
}
function reviewDifference(row, later) {
  const target = state.history[state.history.length - 1 - later];
  const next = target ?? state.summary;
  function change(label, before, after, difference) {
    return { Indicator: label, Before: before, After: after, Difference: difference };
  }
  const metrics = [
    ["Revenue", "RevenueChange"], ["Expenses", "ExpenseChange"], ["Operating", "OperatingDelta"],
  ].map(([field, delta]) =>
    change(t(field), money(row[field]), money(next[field]), money(row[delta])),
  );
  const count = target ? target.Previous : state.actions.length;
  metrics.push(
    change(t("months"), row.BeforeMonths, row.AfterMonths, "—"),
    change(t("Findings"), row.Previous, count, count - row.Previous),
    change(t("Completed"), row.Completed, row.AfterCompleted, row.AfterCompleted - row.Completed),
  );
  const note = row.BeforeMonths == null || row.AfterMonths == null
    ? L("Legacy review: horizon and detailed changes unavailable.",
        "В старой записи нет срока прогноза и подробной истории изменений.")
    : row.BeforeMonths !== row.AfterMonths
      ? L("Different forecast lengths. Compare the totals with care.",
          "Сроки прогноза различаются. Сравнивайте итоги с учётом срока.")
      : "";
  return (
    (note ? '<p class="warn">' + note + "</p>" : "") +
    table(metrics) +
    ["Remaining", "Added", "Removed", "Revised", "NewlyDone", "Reopened"]
      .map((key) => line(t(key), row[key] ?? "N/A"))
      .join("")
  );
}

document.addEventListener("change", (event) => {
  if (!["CompareFrom", "CompareTo"].includes(event.target.name)) return;
  const earlier = Number($("[name=CompareFrom]").value);
  if (event.target.name === "CompareFrom")
    $("#reviewTarget").innerHTML = reviewTarget(earlier);
  const later = Number($("[name=CompareTo]").value);
  $('[data-review-selection="CompareFrom"]').textContent = reviewLabel(earlier);
  $('[data-review-selection="CompareTo"]').textContent = reviewLabel(later);
  const box = $("#reviewDifference");
  function display(row) {
    box.innerHTML = reviewDifference(row, later);
    enhanceTables();
    motion.comparison(box, event.target.name);
  }
  if (later === state.history.length)
    return display(state.history[state.history.length - 1 - earlier]);
  // The read-only comparison must not replace the live plan or mark it dirty.
  box.textContent = L("Comparing…", "Сравнение…");
  const request = { op: "compare_reviews", ru, data: { earlier, later } };
  api.request(JSON.stringify(request), (answer) => {
    if (!box.isConnected || Number($("[name=CompareFrom]").value) !== earlier ||
        Number($("[name=CompareTo]").value) !== later) return;
    const result = JSON.parse(answer);
    if (result.comparison) display(result.comparison);
    else box.textContent = result.error;
  });
});

function historyView() {
  const count = state.history.length;
  const choices = state.history.map((_, i) => count - i - 1);
  const checkpoint = btn("checkpoint", L("Record review", "Зафиксировать проверку"), "", "primary");
  if (!count) {
    return '<div class="baseline"><section><h2>' + L("Current review", "Текущая проверка") +
      '</h2><div class="facts">' +
      line(t("Revenue"), money(state.summary.Revenue)) +
      line(t("Expenses"), money(state.summary.Expenses)) +
      line(t("Findings"), state.actions.length) +
      line(t("Completed"), state.actions.filter((a) => a.Status === "Done").length) +
      "</div></section><aside><h2>" + L("First record", "Первая запись") + "</h2><p>" +
      L("Save a baseline to compare with later reviews.",
        "Сохраните исходные результаты для сравнения с новой проверкой.") +
      "</p>" + checkpoint +
      "</aside></div>";
  }
  return '<div class="sectionbar"><h2>' + L("Compare reviews", "Сравнение проверок") +
    "</h2>" + checkpoint + "</div>" +
    '<div class="fields reviewFields"><label>' +
    reviewField("CompareFrom", choices, count - 1) +
    '</label><label id="reviewTarget">' + reviewTarget(count - 1) + "</label></div>" +
    '<section id="reviewDifference" aria-live="polite">' +
    reviewDifference(state.history[0], count) + "</section><p>" +
    L(
      "Counts use findings with tasks. A missing finding is not proof of resolution. Amount and status changes exclude document checks. Save the project to keep this history.",
      "В подсчёт входят замечания с задачами. Исчезновение кода не доказывает устранение ошибки. Изменения сумм и статусов не учитывают проверку документов. Сохраните проект, чтобы не потерять историю.",
    ) + "</p><details><summary>" +
    L("Manage records", "Управление записями") + " · " + count + "/50</summary>" +
    choices.map((index) =>
      '<div class="row"><span>' + esc(reviewLabel(index)) + "</span>" +
      btn("forgetVersion", L("Remove record", "Удалить запись"), index) + "</div>",
    ).join("") + "</details>";
}

function economicsView() {
  const fields = [
    "Units",
    "UnitPrice",
    "UnitCost",
    "Contribution",
    "MRR",
    "ARR",
    "spend",
    "acquired",
    "churn",
    "CAC",
    "LTV",
    "Multiple",
  ];
  const rows = fields.map((k) => {
    const row = { Indicator: t(k) };
    for (const item of state.economics) {
      const v = item[k];
      row[item.Channel] =
        v == null
          ? "N/A"
          : k === "churn"
            ? number(v) + "%"
            : ["acquired", "Multiple", "Units"].includes(k)
              ? v
              : money(v);
    }
    return row;
  });
  const totals = ["Contribution", "ARR", "Multiple"].map(t);
  return (
    '<div class="economicsSheet"><section>' +
    table(rows, (row) => totals.includes(row.Indicator)) + '</section><aside><h2>' +
    L("Assumptions", "Допущения") + '</h2><div class="sectionbar">' +
    ["B2B", "B2C"]
      .map((name) =>
        btn("cohort", L("Subscription · ", "Подписка · ") + name, name),
      )
      .join("") +
    "</div><p>" +
    L(
      "If each unit is a monthly subscription, MRR is month-one revenue and ARR is MRR × 12. These figures do not predict repeat sales for one-off purchases.",
      "Если каждая единица — месячная подписка, MRR равен выручке первого месяца, ARR = MRR × 12. Для разовых продаж это не прогноз повторных оплат.",
    ) +
    "</p><p>" +
    L(
      "CAC is acquisition spend per new account. LTV is unit contribution divided by monthly churn. These inputs do not change costs or growth.",
      "CAC — затраты на привлечение одного клиента. LTV — маржа на единицу, делённая на долю месячного оттока. Эти параметры не меняют расходы и рост.",
    ) +
    "</p>" +
    btn("project", L("Edit plan", "Изменить план")) + "</aside></div>"
  );
}
function editCohort(channel) {
  activeId = channel;
  const data = state.cohorts[channel] || {};
  dialog(
    L("Subscription · ", "Подписка · ") +
      channel +
      " · " +
      state.project.currency,
    ["spend", "acquired", "churn"]
      .map((k) => input(k, data[k], "text", true))
      .join(""),
    "cohort",
    state.cohorts[channel]
      ? btn("forgetCohort", L("Clear", "Удалить"), channel)
      : "",
  );
}

function sensitivityPanel(model) {
  const rate = state.project.discount_rate;
  const header =
    '<div class="sectionbar"><h2>' +
    scenarioLabel(t("Sensitivity")) +
    "</h2>" +
    btn("project", L("Assumptions", "Допущения"), "limits") +
    "</div>";
  const note =
    "<p>" +
    L(
      "Change in operating profit versus the selected case. Annual discount rate for NPV",
      "Изменение операционной прибыли относительно сценария. Годовая ставка для NPV",
    ) +
    " — " +
    (rate == null ? "N/A" : number(rate) + "%") +
    ".</p>";
  return header + note + '<div id="caseImpact">' + sensitivityBars(model) + "</div>";
}

function sensitivityBars(model) {
  const step = number(state.project.stress_step);
  const bars = model.stress
    .filter((r) => Number(r["Change %"]) !== 0)
    .map((r) => ({
      name: {
        units: L("Volume", "Объём"),
        price: L("Price", "Цена"),
        expenses: t("Expenses"),
      }[r.Driver],
      direction: Number(r["Change %"]) > 0 ? "+" : "−",
      delta: r.OperatingDelta == null ? null : Number(r.OperatingDelta),
    }));
  const max = Math.max(...bars.map((r) => Math.abs(r.delta ?? 0))) || 1;
  const warning = bars.some((r) => r.delta == null)
    ? "<p>" + L(
        "N/A: projected volume exceeds one trillion units. Reduce the sensitivity step.",
        "N/A: прогноз превышает триллион единиц. Уменьшите шаг чувствительности.",
      ) + "</p>"
    : "";
  return (
    warning +
    '<div class="tornado">' +
    bars
      .map(
        (r) =>
          "<div><span>" +
          esc(r.name) +
          " " +
          r.direction +
          step +
          "%</span>" +
          (r.delta == null
            ? "<i></i><strong>N/A</strong>"
            : '<i><b class="' +
              (r.delta < 0 ? "negative" : "") +
              '" style="width:' +
              (Math.abs(r.delta) / max) * 50 +
              '%"></b></i><strong class="' +
              (r.delta < 0 ? "loss" : "positive") +
              '">' +
              esc((r.delta > 0 ? "+" : "") + money(r.delta)) +
              "</strong>") +
          "</div>",
      )
      .join("") +
    "</div>"
  );
}

// Only geometry is computed here. Labels use the reconciled monthly amounts.
function bridgeData(row) {
  const values = [Number(row.VolumeEffect), Number(row.PriceEffect),
    -Number(row.CostDelta), Number(row.ProfitDelta)];
  const levels = [0];
  for (const value of values.slice(0, 3)) {
    levels.push(levels.at(-1) + value);
  }
  return { values, levels };
}

function profitBridge(row) {
  const { values, levels } = bridgeData(row);
  // A shared scale makes bar lengths comparable across months.
  const extent = state.comparisons.flatMap((month) => {
    const data = bridgeData(month);
    return [...data.levels, data.values.at(-1)];
  });
  const low = Math.min(0, ...extent);
  const high = Math.max(0, ...extent);
  const position = (n) => high === low ? 50 : (100 * (n - low)) / (high - low);
  const labels = [
    t("VolumeEffect"),
    t("PriceEffect"),
    L("Expense effect", "Влияние расходов"),
    t("ProfitDelta"),
  ];
  const bars = values
    .map((value, i) => {
      const start = i === 3 ? 0 : levels[i];
      const left = position(Math.min(start, start + value));
      const width = Math.abs(position(start) - position(start + value));
      const tone = value === 0 ? "" : value > 0 ? "positive" : "loss";
      return (
        '<div class="step"><span>' +
        esc(labels[i]) +
        '</span><i><b class="' +
        tone +
        '" style="left:' +
        left +
        "%;width:" +
        width +
        '%"></b></i><strong class="' +
        tone +
        '">' +
        esc((value > 0 ? "+" : "") + money(value)) +
        "</strong></div>"
      );
    })
    .join("");
  const totals = ["PlannedProfit", "ActualProfit"]
    .map((key) => "<div><dt>" + esc(t(key)) + "</dt><dd>" +
      esc(money(row[key])) + "</dd></div>").join("");
  const scale = low !== high
    ? '<div class="bridgeScale"><span></span><div>' +
      '<span>' + esc(money(low, true)) + '</span><span>' +
      esc(money(high, true)) + '</span></div></div>'
    : "";
  return '<dl class="bridgeTotals">' + totals + '</dl><div class="bridge" style="--zero:' +
    position(0) + '%">' + scale + bars + "</div>";
}

function profitView(rows) {
  return (
    '<section class="panel variance"><div class="sectionbar"><h2>' +
    L("Operating profit variance", "Отклонение операционной прибыли") +
    "</h2>" +
    monthField(
      "bridgeMonth",
      rows.map((r) => r.Month),
      bridgeMonth,
      L("Chart month", "Месяц на графике"),
    ) +
    '</div><div id="bridge" aria-live="polite">' +
    profitBridge(rows.find((r) => r.Month === bridgeMonth)) +
    "</div></section>"
  );
}

function selectBridgeMonth(month) {
  const row = state.comparisons.find((r) => r.Month === Number(month));
  const chart = $("#bridge");
  if (!chart || !row || row.Month === bridgeMonth) return false;
  bridgeMonth = row.Month;
  $('[name="bridgeMonth"]').value = String(bridgeMonth);
  document.querySelectorAll(".monthLink").forEach((button) => {
    button.setAttribute("aria-pressed", Number(button.dataset.arg) === bridgeMonth);
  });
  motion.bridge(chart, profitBridge(row));
  return true;
}
