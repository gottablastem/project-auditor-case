function expandChart() {
  const chart = $("#chart");
  const before = reducedMotion.matches ? null : chart.querySelector("figure").getBoundingClientRect();
  const expanded = chart.classList.toggle("expanded");
  document.body.classList.toggle("viewing", expanded);
  const button = chart.querySelector("[data-do=expand]");
  button.title = expanded
    ? L("Restore chart (Esc)", "Свернуть график (Esc)")
    : L("Expand chart", "Развернуть график");
  button.setAttribute("aria-label", button.title);
  button.setAttribute("aria-pressed", expanded);
  if (expanded) {
    chart.setAttribute("role", "dialog");
    chart.setAttribute("aria-modal", "true");
    chart.setAttribute("aria-label", chart.querySelector("h2").textContent);
  } else {
    chart.removeAttribute("role");
    chart.removeAttribute("aria-modal");
    chart.removeAttribute("aria-label");
  }
  button.focus({ preventScroll: true });
  if (!expanded) button.scrollIntoView({ block: "nearest", behavior: "instant" });
  if (before) motion.zoom(chart, before, expanded);
}
document.addEventListener("keydown", (event) => {
  // Native dialogs (including workspace search) own their own Escape and Tab.
  if (event.defaultPrevented || modal.open || !["Tab", "Escape"].includes(event.key)) return;
  const chart = $("#chart.expanded");
  if (!chart) return;
  if (event.key === "Escape") {
    event.preventDefault();
    expandChart();
    return;
  }
  const controls = chart.querySelectorAll('button:enabled, [tabindex="0"]');
  const first = controls[0], last = controls[controls.length - 1];
  if (!chart.contains(document.activeElement) ||
      document.activeElement === (event.shiftKey ? first : last)) {
    event.preventDefault();
    (event.shiftKey ? last : first).focus({ preventScroll: true });
  }
});

function evidenceHTML(finding, task) {
  const values = ["Actual", "Expected", "Deviation"].map((key) => {
    const sign = key === "Deviation" && Number(finding[key]) > 0 ? "+" : "";
    const op = finding.Deviation == null || key === "Actual" ? "" : key === "Expected" ? "−" : "=";
    return '<div><dt><span aria-hidden="true">' + op + "</span>" + esc(t(key)) + "</dt><dd>" + sign +
      esc(findingValue(finding, key)) + "</dd></div>";
  }).join("");
  return (
    '<div class="evidence"><div class="evidenceMeta"><strong>' +
    esc(finding.Severity) + L(" priority", " приоритет") + "</strong><span>" + esc(finding.Assessment) +
    "</span><small>" + esc(finding.ID) + "</small></div>" +
    '<p class="evidenceSource"><b>' + L("Source", "Источник") + '</b> ' +
    esc(finding.Source) + '</p><dl class="evidenceValues">' + values + "</dl>" +
    '<div class="evidenceNotes"><h3>' + esc(t("Impact")) + "</h3><p>" + esc(finding.Impact) + "</p>" +
    "<h3>" + L("Recommended action", "Рекомендуемое действие") +
    "</h3><p>" + esc(finding.Action) + "</p></div>" +
    (task < 0 ? "" : btn("task", L("Edit related task", "Изменить задачу"),
      task, "primary")) + "</div>"
  );
}

// The register and the compact drawer use the same source, values and task.
function inspectFinding(row, animate = true) {
  const finding = state.issues[Number(row.dataset.arg)];
  const task = state.actions.findIndex((a) => a.Related === finding.ID);
  const panel = $(".inspector");
  const previous = $(".register [aria-current]");
  if (previous === row && panel.firstElementChild) return;
  previous?.removeAttribute("aria-current");
  row.setAttribute("aria-current", "true");
  // Keep the opener alive as a stable keyboard return target. Replacing the
  // whole inspector during paging made Escape leave focus on the document.
  if (!panel.firstElementChild) {
    panel.innerHTML = '<div class="caseTitle"><h2></h2>' +
      '<button data-do="finding">' + L("Expand", "Развернуть") +
      glyph("expand") + '</button></div><div class="evidence"></div>';
  }
  panel.querySelector("h2").textContent = finding.Description;
  panel.querySelector("[data-do=finding]").dataset.arg = row.dataset.arg;
  panel.querySelector(".evidence").outerHTML = evidenceHTML(finding, task);
  if (previous && animate) motion.evidence(panel);
}

function mountAudit() {
  const rows = [...document.querySelectorAll(".register .ledgerRow")];
  if (!rows.length) return;
  inspectFinding(rows[0]);
  $(".register").onkeydown = (event) => {
    const row = event.target.closest(".ledgerRow");
    if (!row || !["ArrowUp", "ArrowDown"].includes(event.key)) return;
    event.preventDefault();
    const next = rows[rows.indexOf(row) + (event.key === "ArrowUp" ? -1 : 1)];
    if (!next) return;
    next.focus();
    if ($(".inspector").clientWidth) inspectFinding(next);
  };
}

function findingPanel(i) {
  const finding = state.issues[i];
  const task = state.actions.findIndex((a) => a.Related === finding.ID);
  const visible = [...document.querySelectorAll(".ledgerRow[data-do=finding]")]
    .map((row) => Number(row.dataset.arg));
  const position = visible.indexOf(i);
  if (position >= 0 && $(".inspector")?.clientWidth) {
    const row = document.querySelectorAll(".register .ledgerRow")[position];
    if (!row.hasAttribute("aria-current")) inspectFinding(row, false);
  }
  const pager = position < 0 || visible.length < 2 ? "" :
    '<nav class="evidencePager" aria-label="' + L("Findings", "Замечания") + '">' +
    (position > 0
      ? btn("finding", L("Previous", "Назад"), visible[position - 1])
      : '<button type="button" disabled>' + L("Previous", "Назад") + "</button>") +
    "<span>" + (position + 1) + " / " + visible.length + "</span>" +
    (position < visible.length - 1
      ? btn("finding", L("Next", "Далее"), visible[position + 1])
      : '<button type="button" disabled>' + L("Next", "Далее") + "</button>") +
    "</nav>";
  const paging = modal.open && modal.classList.contains("findingPanel");
  dialog(finding.Description, evidenceHTML(finding, task) + pager);
  modal.className = "drawer findingPanel";
  const heading = modal.querySelector("h2");
  heading.tabIndex = -1;
  heading.focus({preventScroll: true});
  if (paging) motion.evidence(modal);
}

function reorderTable(body, rows) {
  const scroller = body.closest(".table");
  const animate = scroller && !reducedMotion.matches && !document.hidden;
  // A reversal can put every amount over a different row. Sort once, then
  // reveal only the changed, visible lines where they actually belong.
  const changed = animate ? rows.filter((row, i) => body.rows[i] !== row) : [];
  if (animate) motion.stop(true);
  body.replaceChildren(...rows);
  if (!changed.length) return;
  const viewport = scroller.getBoundingClientRect();
  const visible = [];
  for (const row of changed) {
    const bounds = row.getBoundingClientRect();
    if (bounds.top >= viewport.bottom || visible.length >= 10) break;
    if (bounds.bottom > viewport.top) visible.push(row);
  }
  visible.forEach((row, i) =>
    motion.play(row, "table-sort", [{ opacity: .76 }, {}], 165, i * 12));
}

// Chromium may leave a partially visible keyboard target hidden behind
// the sticky first column. Use its actual width, including any manual resize.
function revealTableControl(event) {
  const button = event.target;
  const cell = button.closest("th,td");
  if (!cell?.cellIndex || !button.matches(":focus-visible")) return;
  const viewport = cell.closest(".table");
  if (!viewport || viewport.scrollWidth <= viewport.clientWidth) return;
  const left = cell.parentElement.cells[0].getBoundingClientRect().right + 5;
  const right = viewport.getBoundingClientRect().left + viewport.clientWidth - 5;
  const box = button.getBoundingClientRect();
  if (box.left < left) viewport.scrollLeft += box.left - left;
  else if (box.right > right) viewport.scrollLeft += box.right - right;
}

function enhanceTables() {
  for (const table of document.querySelectorAll("main table")) {
    table.addEventListener("focusin", revealTableControl);
    for (const [index, th] of [...table.tHead.rows[0].cells].entries()) {
      if (!th.textContent) continue;
      const sort = document.createElement("button");
      sort.className = "sort";
      sort.textContent = th.textContent;
      sort.title = L("Sort column", "Сортировать столбец");
      sort.onclick = () => {
        const order = th.getAttribute("aria-sort") === "ascending" ? -1 : 1;
        table.querySelector("[aria-sort]")?.removeAttribute("aria-sort");
        th.setAttribute("aria-sort", order === 1 ? "ascending" : "descending");
        const body = table.tBodies[0];
        const collator = new Intl.Collator(ru ? "ru" : "en", { numeric: true });
        const rows = [...body.rows].map((row) => {
          const raw = row.cells[index].textContent.trim();
          const value = raw
            .replace(/[−]/g, "-")
            .replace(/,/g, ru ? "." : "")
            .replace(/[^0-9.+-]/g, "");
          return { row, raw, n: value !== "" ? Number(value) : NaN };
        });
        rows.sort((a, b) => {
          if (a.raw === "N/A" || b.raw === "N/A")
            return Number(a.raw === "N/A") - Number(b.raw === "N/A");
          return (
            order *
            (Number.isFinite(a.n) && Number.isFinite(b.n)
              ? a.n - b.n
              : collator.compare(a.raw, b.raw))
          );
        });
        reorderTable(body, rows.map((entry) => entry.row));
      };
      const grip = document.createElement("span");
      grip.className = "grip";
      grip.title = L(
        "Drag to resize · double-click to reset",
        "Тяните для изменения ширины · двойной щелчок для сброса",
      );
      grip.onpointerdown = (e) => {
        const start = e.clientX,
          width = th.offsetWidth;
        grip.setPointerCapture(e.pointerId);
        grip.onpointermove = (event) => {
          th.style.minWidth =
            Math.max(70, width + event.clientX - start) + "px";
        };
        grip.onlostpointercapture = () => (grip.onpointermove = null);
      };
      grip.ondblclick = () => (th.style.minWidth = "");
      th.replaceChildren(sort, grip);
    }
  }
}
