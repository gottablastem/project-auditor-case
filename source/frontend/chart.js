function mountChart() {
  const root = $("#chart");
  root.innerHTML =
    '<div class="chartHead"><h2></h2><nav aria-label="' +
    L("Chart series", "Ряды графика") + '"></nav></div><div class="legend"></div><figure tabindex="0" role="group"><svg></svg><output hidden></output></figure>';
  const months = state.months.length,
    code = state.rate.target;
  const series = (name, rows, key) => ({
    name,
    values: rows.map((r) => Number(r[key])),
    formatted: rows.map((r) => money(r[key])),
  });
  const views =
    page === 0
      ? [
          {
            title: L("Revenue & costs", "Доходы и расходы"),
            series: ["Revenue", "Expenses"].map((k) =>
              series(t(k), state.months, k),
            ),
          },
          {
            title: L("Cash balance", "Остаток"),
            series: [series(t("Cash"), state.months, "Cash")],
          },
          {
            title: L("Cash flow", "Поток"),
            series: [series(t("Flow"), state.months, "Flow")],
          },
        ]
      : [
          {
            title: t(driver),
            series: Object.entries(state.models).map(([key, m]) =>
              series(t(key), m.months, driver),
            ),
          },
        ];
  const el = (s) => root.querySelector(s),
    svg = el("figure svg"),
    plot = el("figure"),
    tip = el("output");
  el(".chartHead").insertAdjacentHTML(
    "beforeend",
    tool("expand", "expand", L("Expand chart", "Развернуть график"), true),
  );
  const title =
    page === 2 ? t(driver) : ru ? "Прогноз по месяцам" : "Monthly forecast";
  el("h2").textContent = title;
  plot.setAttribute(
    "aria-label",
    title +
      (ru
        ? " · стрелки влево и вправо для просмотра"
        : " · use arrow keys to inspect"),
  );
  let mode = 0,
    index = 0,
    start,
    step;
  const fmt = new Intl.NumberFormat(ru ? "ru" : "en", {
    maximumSignificantDigits: 3,
  });
  function label(n) {
    for (const [factor, en, local] of [
      [1e12, "T", " трлн"],
      [1e9, "B", " млрд"],
      [1e6, "M", " млн"],
      [1e3, "k", " тыс."],
    ]) {
      if (Math.abs(n) >= factor)
        return fmt.format(n / factor) + (ru ? local : en);
    }
    return fmt.format(n);
  }
  views.forEach((v, i) => {
    const b = document.createElement("button");
    b.type = "button";
    b.textContent = v.title;
    b.onclick = () => {
      if (mode === i) return;
      mode = i;
      motion.plot(root, draw);
    };
    if (views.length > 1) el("nav").append(b);
  });
  const legend = el(".legend");
  const tabs = root.querySelectorAll("nav button");
  let lastMode, lastWidth, lastHeight;
  function draw() {
    const w = plot.clientWidth;
    let h = plot.clientHeight;
    if (!w || !h) return;
    if (w === lastWidth && h === lastHeight && mode === lastMode) return;
    const modeChanged = lastMode !== mode;
    if (modeChanged) motion.queue("pointer", null);
    const restore = !tip.hidden && !modeChanged && document.activeElement === plot;
    lastWidth = w;
    lastMode = mode;
    const v = views[mode],
      series = v.series,
      all = series.flatMap((s) => s.values);
    // A pure rail or window resize changes coordinates, not the series list.
    // Avoid invalidating the legend and forcing a second synchronous layout.
    const direct = page === 0 && mode === 0 && (w >= 530 || (innerWidth > 1150 && w >= 420));
    if (modeChanged || legend.hidden !== direct) {
      if (modeChanged) {
        tabs.forEach((b, i) => b.setAttribute("aria-pressed", mode === i));
        const items = series.map((s, i) => {
          const span = document.createElement("span"),
            key = document.createElement("b");
          if (page === 2 || mode !== 2) key.className = "keyline key" + i;
          span.append(key, s.name);
          return span;
        });
        const unit = document.createElement("em");
        unit.textContent = code;
        legend.replaceChildren(...items, unit);
      }
      legend.hidden = direct;
      // Changing the legend can change the available plot height.
      h = plot.clientHeight;
    }
    lastHeight = h;
    const lo = Math.min(0, ...all),
      hi = Math.max(0, ...all);
    const extent = hi - lo || 1,
      base = 10 ** Math.floor(Math.log10(extent / 4));
    const tick =
      base *
      [1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10].find((i) => i * base >= extent / 4);
    const min = Math.floor(lo / tick) * tick,
      max = Math.ceil((hi || (!lo ? 1 : 0)) / tick) * tick;
    const y = (a) => 14 + ((max - a) * (h - 43)) / (max - min);
    const grid = Array.from(
      { length: Math.round((max - min) / tick) + 1 },
      (_, i) => min + tick * i,
    );
    start = Math.max(34, ...grid.map((n) => label(n).length * 6.6 + 10));
    // Reserve room only when series can be named next to their endpoints.
    const labels = direct ? series.map((line) => ({
      name: line.name,
      value: line.formatted.at(-1),
      position: y(line.values.at(-1)),
    })) : [];
    const margin = direct ? Math.max(119, ...labels.map((p) => p.value.length * 8 + 22)) : 3;
    const finish = w - margin;
    step = (finish - start) / months;
    const x = (i) => start + step * (i + 0.5);
    const bw = Math.min(47, step * 0.61);
    let html = grid
      .map(
        (n) =>
          '<line x1="' +
          start +
          '" y1="' +
          y(n) +
          '" x2="' +
          finish +
          '" y2="' +
          y(n) +
          '" stroke="' + (n === 0 ? "var(--hair)" : "var(--rule)") +
          '"/><text x="0" y="' +
          (y(n) + 4) +
          '">' +
          label(n) +
          "</text>",
      )
      .join("");
    const stride = Math.ceil(
      months / Math.max(1, Math.floor((finish - start) / 22)),
    );
    const bars = page === 0 && mode === 2;
    const points = (values) => values.map((n, i) => x(i) + "," + y(n));
    if (page === 0 && mode === 0 && months > 1) {
      // The shaded spread is monthly operating profit or loss.
      const band = [
        ...points(series[0].values),
        ...points(series[1].values).reverse(),
      ];
      html +=
        '<polygon points="' + band.join(" ") +
        '" fill="var(--bar)" fill-opacity=".09" fill-rule="evenodd"/>';
    }
    // Keep room for the selected tab even with long forecasts. A range
    // shares one transform around zero; the individual values never change.
    const span = Math.ceil(months / 8);
    let columns = "";
    series[0].values.forEach((n, i) => {
      if (bars) {
        if (i % span === 0) columns += "<g>";
        columns +=
          '<rect class="bar' + (n < 0 ? " negative" : "") +
          '" x="' +
          (x(i) - bw / 2) +
          '" y="' +
          Math.min(y(n), y(0)) +
          '" width="' +
          bw +
          '" height="' +
          Math.abs(y(n) - y(0)) +
          '" rx="2" fill="var(--' +
          (n < 0 ? "bad" : "bar") +
          ')"/>';
        if ((i + 1) % span === 0 || i + 1 === months) columns += "</g>";
      }
      if (!(i % stride))
        html +=
          '<text x="' +
          x(i) +
          '" y="' +
          (h - 5) +
          '" text-anchor="middle">' +
          String(i + 1).padStart(2, "0") +
          "</text>";
    });
    if (bars) html += '<g class="columns">' + columns + "</g>";
    if (direct) {
      // Closely spaced or identical final values must never overlap.
      const [top, bottom] = [...labels].sort((a, b) => a.position - b.position);
      top.anchor = Math.max(18, Math.min(top.position, h - 78));
      bottom.anchor = Math.max(top.anchor + 44, Math.min(bottom.position, h - 34));
      html += '<text x="0" y="' + (h - 5) + '">' + esc(code) + '</text>';
    }
    if (!bars)
      series.forEach((line, j) => {
        const paint = ["var(--bar)", "var(--gold)", "var(--third)"][j];
        html +=
          '<marker id="end-' + j + '" markerUnits="userSpaceOnUse" markerWidth="12" markerHeight="12" refX="6" refY="6">' +
          '<circle class="endpoint" cx="6" cy="6" r="4" fill="' + paint + '" stroke="var(--bg)" stroke-width="2"/></marker>' +
          '<polyline class="trend" marker-end="url(#end-' + j + ')" pathLength="1" points="' +
          points(line.values).join(" ") +
          '" fill="none" stroke="' +
          paint +
          '" stroke-width="' +
          (j ? 2 : 2.6) +
          '" stroke-linecap="round" stroke-linejoin="round"/>';
        if (direct) {
          const label = labels[j];
          const origin = x(months - 1);
          const left = finish + 13;
          html +=
            '<g class="guide"><path d="M' + origin + ' ' + label.position + ' L' + (finish + 5) + ' ' +
            label.anchor + '" stroke="' + paint + '" stroke-width="1" opacity=".8"/>' +
            '<text x="' + left + '" y="' + (label.anchor - 3) +
            '" class="seriesName">' + esc(label.name) + '</text>' +
            '<text x="' + left + '" y="' + (label.anchor + 15) +
            '" class="seriesValue" style="fill:' + (j ? "var(--fg)" : paint) + '">' +
            esc(label.value) + '</text></g>';
        }
      });
    svg.setAttribute("viewBox", "0 0 " + w + " " + h);
    svg.setAttribute("preserveAspectRatio", "none");
    svg.innerHTML =
      html +
      '<rect id="cursor" fill="var(--ink)" opacity=".08" width="' +
      step +
      '" height="' +
      (h - 20) +
      '" visibility="hidden"/>';
    if (page === 2) markScenario();
    tip.hidden = true;
    if (restore) highlight(index);
  }
  function highlight(i) {
    const next = Math.min(months - 1, Math.max(0, i));
    if (next === index && !tip.hidden) return;
    index = next;
    const x = start + step * index;
    el("#cursor").setAttribute("x", x);
    el("#cursor").setAttribute("visibility", "visible");
    tip.textContent =
      (ru ? "Месяц " : "Month ") +
      (index + 1) +
      "\n" +
      views[mode].series
        .map((s) => s.name + "   " + s.formatted[index])
        .join("\n");
    tip.hidden = false;
    const width = plot.clientWidth;
    const scale = width / lastWidth;
    const tipWidth = tip.offsetWidth;
    tip.style.left =
      Math.max(
        0,
        Math.min(
          width - tipWidth,
          x > lastWidth / 2 ? x * scale - tipWidth - 5 : (x + step) * scale + 5,
        ),
      ) + "px";
  }
  function clear() {
    motion.queue("pointer", null);
    tip.hidden = true;
    el("#cursor")?.setAttribute("visibility", "hidden");
  }
  // Pointer devices can send hundreds of samples per frame. Read plot
  // geometry once for the latest sample. Keyboard and presses stay immediate.
  let pointerX;
  function point() {
    if (!plot.isConnected) return;
    const bounds = plot.getBoundingClientRect();
    if (!bounds.width) return;
    const x = (pointerX - bounds.left) * lastWidth / bounds.width;
    highlight(Math.floor((x - start) / step));
  }
  plot.onpointerdown = (event) => {
    motion.queue("pointer", null);
    pointerX = event.clientX;
    point();
  };
  plot.onpointermove = (event) => {
    pointerX = event.clientX;
    motion.queue("pointer", point);
  };
  plot.onpointercancel = clear;
  plot.onpointerleave = (e) => {
    if (e.pointerType === "mouse") clear();
  };
  plot.onblur = clear;
  plot.onkeydown = (e) => {
    if (e.key === "Escape") clear();
    if (["ArrowRight", "ArrowLeft"].includes(e.key)) {
      e.preventDefault();
      motion.queue("pointer", null);
      highlight(index + (e.key === "ArrowRight" ? 1 : -1));
    }
  };
  // Make the initial series and keyboard cursor available before the next resize.
  draw();
  // Scale the existing plot during a rail transition. Rebuild tick labels and
  // geometry once at rest, not on every frame or after leaving this page.
  const workspace = $("#workspace");
  let waiting;
  function fit() {
    if (!plot.isConnected || waiting) return;
    // A reversed transition rejects .finished. Check the replacement on
    // the next frame instead of redrawing the SVG at an intermediate width.
    const transition = !reducedMotion.matches && !document.hidden &&
      (workspace.getAnimations().find((a) =>
        a.transitionProperty === "grid-template-columns" && a.playState === "running") ||
       svg.getAnimations({subtree: true}).find((a) =>
        (a.id === "series" || a.id === "trace") && a.playState === "running"));
    if (!transition) return draw();
    waiting = transition;
    const settled = () => {
      if (waiting !== transition) return;
      waiting = null;
      if (plot.isConnected) motion.queue("fit", fit);
    };
    transition.finished.then(settled, settled);
  }
  const resize = new ResizeObserver(fit);
  resize.observe(plot);
  observer = {
    disconnect() {
      resize.disconnect();
      waiting = null;
      motion.queue("fit", null);
      motion.queue("pointer", null);
    },
  };
}
