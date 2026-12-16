// The DOM always contains the final values. Only their visual layers move.
const motion = (() => {
  const running = new Set();
  const morphs = new Set();
  const limit = 12;
  let previousPage;
  // A full-sheet resize may cost several frames in software WebEngine.
  // Sample at most three full slides (six attempts), never while idle. Switch only
  // after two slow, uninterrupted transitions, never during a reversal.
  const root = document.documentElement;
  root.toggleAttribute("data-lean", navigator.hardwareConcurrency <= 2);
  const grid = $("#workspace");
  let attempts = 0, slidesMeasured = 0, slowSlides = 0, railSample;
  const isRailTransition = (event) =>
    event.target === grid && event.propertyName === "grid-template-columns";
  function stopRailSample() {
    const sample = railSample;
    if (sample) {
      cancelAnimationFrame(sample.frame);
      railSample = null;
    }
    return sample;
  }
  grid.addEventListener("transitionstart", (event) => {
    if (!isRailTransition(event) || root.hasAttribute("data-lean") ||
        slidesMeasured >= 3 || attempts >= 6 || reducedMotion.matches || document.hidden) return;
    attempts++;
    stopRailSample();
    const sample = railSample = { frame: 0, last: 0, slow: 0 };
    // Read frame timestamps, not Animation.playState. Reading the animation
    // inside rAF forces its live grid style/layout before paint.
    function inspect(now) {
      if (railSample !== sample) return;
      if (document.hidden || reducedMotion.matches) return stopRailSample();
      if (sample.last && now - sample.last > 40) sample.slow++;
      sample.last = now;
      sample.frame = requestAnimationFrame(inspect);
    }
    sample.frame = requestAnimationFrame(inspect);
  });
  grid.addEventListener("transitioncancel", (event) => {
    if (isRailTransition(event)) stopRailSample();
  });
  grid.addEventListener("transitionend", (event) => {
    if (!isRailTransition(event)) return;
    const sample = stopRailSample();
    if (!sample || document.hidden || reducedMotion.matches) return;
    if (sample.last && event.timeStamp - sample.last > 40) sample.slow++;
    slidesMeasured++;
    if (sample.slow >= 3) slowSlides++;
    if (slowSlides >= 2) root.setAttribute("data-lean", "");
  });

  function stop(keepMarker = false) {
    // Sorting, inspecting a row or changing the plot must not teleport
    // the still-travelling chapter marker to its final position.
    for (const animation of running) {
      if (keepMarker && animation.id === "chapter" && animation.effect.target.isConnected) continue;
      animation.cancel();
      running.delete(animation);
    }
    for (const shape of morphs) shape.remove();
    morphs.clear();
  }
  // A single, one-shot frame queue for the live plot. A newer hover/fit
  // replaces its predecessor. There is deliberately no idle animation loop.
  let frame = 0;
  const jobs = new Map();
  function flush() {
    frame = 0;
    const batch = [...jobs.values()];
    jobs.clear();
    for (const apply of batch) apply();
  }
  function queue(key, apply) {
    if (apply) {
      if (document.hidden) return;
      jobs.set(key, apply);
      if (!frame) frame = requestAnimationFrame(flush);
    } else {
      jobs.delete(key);
      if (frame && !jobs.size) {
        cancelAnimationFrame(frame);
        frame = 0;
      }
    }
  }
  function interrupt() {
    stopRailSample();
    stop();
    queue("pointer", null);
    if (frame) {
      cancelAnimationFrame(frame);
      flush();
    }
  }
  reducedMotion.addEventListener("change", interrupt);
  document.addEventListener("visibilitychange", interrupt);
  function theme(icon) {
    if (document.hidden || reducedMotion.matches) return;
    // Change the palette without resetting selected rows, filters or the plot.
    // Avoid starting hundreds of per-cell color transitions in dense tables.
    document.documentElement.setAttribute("data-recolor", "");
    queue("palette", () => document.documentElement.removeAttribute("data-recolor"));
    for (const effect of running) {
      if (effect.id === "theme") {
        effect.cancel();
        running.delete(effect);
      }
    }
    play(icon, "theme", [
      { transform: "rotate(-40deg) scale(.74)" },
      { transform: "rotate(4deg) scale(1.06)", offset: .68 }, {},
    ], 260);
  }
  modal.addEventListener("close", () => {
    if (modal.open) return;
    for (const animation of running) {
      if (!animation.effect.target.isConnected || modal.contains(animation.effect.target)) {
        animation.cancel();
        running.delete(animation);
      }
    }
    const source = returnTo?.deref();
    returnTo = null;
    if (source?.isConnected) {
      play(source.querySelector(".icon, .badge, b"), "return", [{ opacity: .76 }, {}], 140);
    }
  });

  // One short-lived sequence per interaction, including detached WebEngine
  // nodes during a rapid redraw. Never leave a forwards-fill layer behind.
  function play(target, id, frames, duration, delay = 0, pseudoElement,
    easing = "cubic-bezier(.2,.75,.22,1)") {
    if (!target?.animate || reducedMotion.matches || document.hidden ||
        running.size + morphs.size >= limit) return;
    const animation = target.animate(frames, {
      id, delay, duration, pseudoElement, fill: "backwards",
      easing,
    });
    running.add(animation);
    animation.onfinish = animation.oncancel = () => running.delete(animation);
  }
  // Decelerate to the final pixel without a reverse pass over text.
  function arrive(node, id, x, y, delay = 0, duration = 355) {
    play(node, id, [
      { transform: `translate(${x}px,${y}px)`, opacity: .68 }, {},
    ], duration, delay, undefined, "cubic-bezier(.18,.67,.26,1)");
  }

  function each(selector, count, apply, root = document) {
    const nodes = root.querySelectorAll(selector);
    for (let i = 0; i < Math.min(count, nodes.length); i++) apply(nodes[i], i);
  }

  // Sample the painted marker rather than the old destination, before
  // aria-current is moved and its pseudo element ceases to exist.
  function marker(node, pseudo) {
    if (!node || reducedMotion.matches || !running.size) return 0;
    const transform = getComputedStyle(node, pseudo).transform;
    return transform === "none" ? 0 : new DOMMatrixReadOnly(transform).m42;
  }
  // A filter rebuilds its buttons. Keep just the painted underline, not
  // a reference to the old DOM. A second click can reverse it in flight.
  function underline(button) {
    if (!button) return;
    const rect = button.getBoundingClientRect();
    const transform = getComputedStyle(button, "::after").transform;
    const matrix = transform === "none" ? null : new DOMMatrixReadOnly(transform);
    return { center: rect.left + rect.width / 2 + (matrix?.m41 || 0),
      width: rect.width * (matrix?.m11 || 1), bottom: rect.bottom };
  }
  function followTab(from, button, id) {
    if (!from?.width || !button) return;
    const to = button.getBoundingClientRect();
    if (!to.width) return;
    // Do not sweep across text when two tabs wrap onto different lines.
    const wrapped = Math.abs(to.bottom - from.bottom) > 4;
    const dx = wrapped ? 0 : from.center - to.left - to.width / 2;
    const start = wrapped ? .32 : from.width / to.width;
    // Bound the stretch by the nearer edge's remaining travel, including reversals.
    const room = Math.max(0, Math.abs(dx) / to.width - Math.abs(start - 1) / 2);
    const span = (start + 1) / 2 + Math.min(.55, room * .28);
    play(button, id, [
      { transform: `translateX(${dx}px) scaleX(${start})`, easing: "ease-in" },
      { transform: `translateX(${dx * .5}px) scaleX(${span})`, offset: .36,
        easing: "cubic-bezier(.15,.7,.22,1)" },
      { transform: "translateX(0) scaleX(1)" },
    ], 305, 0, "::after", "linear");
  }

  // Read only the previous visible geometry. This map never leaves render().
  function measure() {
    if (reducedMotion.matches || document.hidden) return;
    if (page !== previousPage) {
      // Continue from the visible marker if another chapter was picked mid-flight.
      const current = rail.querySelector("[aria-current]");
      const next = rail.querySelector('[data-do="nav"][data-arg="' + page + '"]');
      if (!next || !current?.offsetHeight) return;
      // The rail survives the page change. Measure both ends here, before
      // replacing the sheet, so we never flush its layout to move the marker.
      const shift = current.getBoundingClientRect().top - next.getBoundingClientRect().top;
      return { shift: shift + marker(current, "::after") };
    }
    const active = $("main .segment .active");
    return {
      active: active?.dataset.arg, tab: underline(active),
      theme: document.documentElement.dataset.theme,
      language: document.documentElement.lang,
    };
  }

  // Starting an animation on ::after makes WebEngine resolve its style.
  // Do it while only the rail has changed, before mounting a dense sheet.
  function beginChapter(layout) {
    if (previousPage === page) return 1;
    stop();
    if (reducedMotion.matches || document.hidden) return 1;
    const shift = layout?.shift;
    const items = [...rail.querySelectorAll("[data-do=nav]")];
    const previous = items.find((b) => Number(b.dataset.arg) === previousPage);
    const current = items.find((b) => Number(b.dataset.arg) === page);
    const direction = items.indexOf(current) < items.indexOf(previous) ? -1 : 1;
    if (previous && current && shift !== undefined) {
      // The leading edge leaves first; the trailing edge catches up at the icon.
      play(current, "chapter", [
        { transform: `translateY(${shift}px)`, easing: "ease-in" },
        { transform: `translateY(${shift * .62}px) scaleY(${Math.min(3, 1 + Math.abs(shift) / 75)})`,
          offset: .34, easing: "cubic-bezier(.2,.8,.24,1)" },
        { transform: `translateY(${shift * .04}px) scaleY(1.05)`, offset: .76 },
        {},
      ], 375, 0, "::after", "linear");
      // Keep the icon centred while the section marker catches up.
      play(current.querySelector(".icon"), "chapter-icon", [
        { opacity: .72 }, {},
      ], 220, 135, undefined, "ease-in-out");
    }
    return direction;
  }

  function render(layout, direction) {
    const before = previousPage;
    previousPage = page;
    if (before === page) stop(true);
    if (reducedMotion.matches || document.hidden) return;
    const entering = before !== page;
    if (!entering && (!layout || layout.theme !== document.documentElement.dataset.theme ||
        layout.language !== document.documentElement.lang)) return;
    if (entering) arrive($("main .identity"), "chapter-title", -12, direction * 13, 30, 375);
    if (!entering && layout.tab) {
      const current = $("main .segment .active");
      if (layout.active !== current?.dataset.arg) followTab(layout.tab, current, "filter-tab");
    }
    switch (page) {
      case 0:
        if (!entering) return;
        // Lead with the total. The statement's leaders then connect labels
        // to the reconciled amounts while the corresponding forecast draws.
        arrive($(".metrics [data-key=Flow] dd"), "net-flow", -20, 0, 60, 395);
        arrive($(".flowNote"), "period", 0, 10, 112);
        each(".metrics [data-key]:not([data-key=Flow]) .move", 4,
          (bar, i) => grow(bar, "reconciliation", 110 + 56 * i, false));
        trace($("#chart"), 120);
        break;
      case 1:
      case 3:
      case 5:
        register(entering);
        break;
      case 2:
        if (entering) trace($("#chart"), 40);
        else if ($("main .segment .active")?.dataset.arg === layout.active) return;
        // The figures and curves are shared. Carry the tab selection down
        // through two small marks, without dimming or retracing the data.
        play($(".legend .currentCase b"), "scenario-key", [
          { transform: "scaleX(.25)", opacity: .55 }, {},
        ], 210, 65);
        play($(".scenarioSheet + .table .currentCase .sort"), "scenario", [
          { transform: "scaleX(.15)", opacity: .45 }, {},
        ], 245, 125, "::before");
        break;
      case 4:
        arrive($(".documentTools"), "document", 0, direction * 10, 55);
        arrive($(".documentFindings h2"), "source", -17, 0, 90);
        each(".documentCoverage strong", 4, (node, i) =>
          arrive(node, "coverage", 14, 0, 153 + i * 41));
        break;
      case 6:
        if (!entering) return;
        each(".exports button", 5, (button, i) => {
          arrive(button.querySelector("b"), "format", -18, 0, 38 + i * 39);
          arrive(button.querySelector("span"), "description", 0, direction * 9, 110 + i * 37);
        });
        break;
      case 7:
        each(".bridgeTotals > div", 2, (total, i) =>
          arrive(total, "totals", i ? 14 : -14, 0, 60 + i * 35));
        each(".step b", 4, (bar, i) =>
          grow(bar, "contribution", 100 + i * 69, bar.classList.contains("loss")));
        arrive($(".comparisonHeading"), "comparison", 0, 8, 245);
        break;
      case 8:
        if ($("#reviewDifference")) {
          column(2, "baseline", 3, 44);
          column(3, "revision", 3, 128);
          column(4, "difference", 3, 212);
        } else {
          each("main .facts .row", 4, (node, i) =>
            arrive(node, "checkpoint", -12, 0, 55 + i * 55));
        }
        break;
      case 9:
        // Compare both channels in reading order, opposite the row labels.
        column(2, "business", 4, 60);
        column(3, "consumer", 4, 140);
        break;
      case 10:
        if (!entering) return;
        each(".prefSection", 3, (section, i) => {
          // Keep the ruled rows and all controls on their final grid, even mid-transition.
          arrive(section.querySelector("h2"), "preferences", -8, 0, 32 + i * 46, 270);
          play(section.querySelector(".prefRow > span"), "preference-detail",
            [{ opacity: .7 }, {}], 230, 72 + i * 46);
        });
        break;
    }
  }

  // Reveal values on their final grid. Translating just the first few cells
  // crosses neighbouring columns and clips the top of a newly opened table.
  function reveal(node, id, delay) {
    play(node, id, [{ opacity: .76 }, {}], 205, delay);
  }

  function column(n, id, count, delay) {
    const rows = $("main .table tbody")?.rows;
    if (!rows) return;
    for (let i = 0; i < Math.min(count, rows.length); i++) {
      reveal(rows[i].cells[n - 1], id, delay + i * 24);
    }
  }

  function grow(bar, id, delay, reverse) {
    const transformOrigin = reverse ? "right" : "left";
    play(bar, id, [
      { transformOrigin, transform: "scaleX(.025)", opacity: .50 },
      { transformOrigin, transform: "scaleX(1)", opacity: 1 },
    ], 355, delay);
  }

  function trace(chart, delay) {
    if (!chart) return;
    each(".trend", 3, (line, i) => {
      const wait = delay + i * 58;
      play(line, "trace", [
        { strokeDasharray: "1 1", strokeDashoffset: "1" },
        { strokeDasharray: "1 1", strokeDashoffset: "0" },
      ], 435, wait);
      if (page === 2) {
        const dot = chart.querySelectorAll(".endpoint")[i];
        play(dot, "terminus", [{ opacity: .25 }, {}], 155, wait + 290);
      }
    }, chart);
  }

  const narrowAudit = matchMedia("(max-width: 929px)");
  function register(entering) {
    const items = document.querySelectorAll("main .item, .register .ledgerRow");
    if (page === 3) {
      // Only occupied cells take part, in distance order from the selection.
      const picked = $(".grid [aria-pressed=true]")?.dataset.arg || "5-5";
      const [y, x] = picked.split("-").map(Number);
      each(".grid button:not([disabled])", 5, (cell) => {
        const [cy, cx] = cell.dataset.arg.split("-").map(Number);
        const distance = Math.hypot(cx - x, cy - y);
        play(cell, "matrix", [{ opacity: .66 }, {}], 345, Math.round(32 * distance));
      });
    } else if (page === 5) {
      arrive($(".taskProgress"), "progress", -17, 0, 40);
    } else if (entering && !narrowAudit.matches) {
      const inspector = $(".inspector");
      if (inspector) evidence(inspector);
    }
    // A translated subset can cross a stationary row or the risk filter.
    // Reveal in place on entry; do not replay retained rows on each filter.
    for (let i = 0; i < Math.min(4, items.length); i++) {
      if (entering) play(items[i], "register", [{ opacity: .84 }, {}], 165, i * 22);
      if (page === 5) play(items[i].querySelector(".badge"), "status",
        [{ opacity: .68 }, {}], 205, 70 + 30 * i);
    }
    if (!items.length) arrive($("main .empty"), "empty", 0, 11);
  }

  // Keep the initiating element weakly reachable only until its dialog closes.
  let trigger, returnTo;
  function command(button) {
    trigger = button;
    queueMicrotask(() => { trigger = null; });
  }
  function sheet(opening) {
    const form = modal.firstElementChild;
    const source = trigger?.isConnected ? trigger.getBoundingClientRect() : null;
    if (source && !modal.contains(trigger)) returnTo = new WeakRef(trigger);
    // The caller can still set the kind (search, navigation or evidence).
    queueMicrotask(() => {
      if (!modal.open || form !== modal.firstElementChild || reducedMotion.matches) return;
      const detail = modal.matches(".findingPanel");
      if (!detail) stop(true);
      // Keep project forms on one static surface, even on the first frame.
      if (modal.matches(".projectEditor")) return;
      // Paging inside an existing drawer moves its contents, not the shell.
      if (detail && !opening) return;
      const side = modal.matches(".drawer");
      const bottom = modal.matches(".navigationSheet") && innerWidth <= 760;
      // Anchor edge sheets to the viewport. Scaling the text and passing the
      // resting edge exposed a gap, then moved the controls back a second time.
      const dy = side ? 0 : bottom ? 24 : source
        ? Math.max(-14, Math.min(14, (source.y + source.height / 2 - innerHeight / 2) * .06))
        : 10;
      if (root.hasAttribute("data-lean")) {
        play(form.querySelector(".close"), "surface", [{opacity: .6}, {}], 165);
      } else {
        const frames = {
          transform: [`translate(${side ? 34 : 0}px,${dy}px)`, "translate(0,0)"],
          opacity: [.8, 1],
        };
        play(modal, "surface", frames, side ? 285 : 230, 0, undefined,
          "cubic-bezier(.2,.72,.24,1)");
      }
      if (detail) return;
      play(form.querySelector("h2"), "surface-title", [{ opacity: .72 }, {}], 185, 35);
      each(".files button, .sheetNav .navGroup, :scope > label, :scope > .fields",
        4, (node, i) => play(node, "option", [{ opacity: .72 }, {}], 205, 45 + i * 24), form);
    });
  }

  document.addEventListener("toggle", (event) => {
    const block = event.target;
    if (!block.isConnected || !block.matches("main details[open]") || reducedMotion.matches) return;
    each(".facts .row, .detail h3, :scope > .row, :scope > .table > table > thead",
      4, (node, i) => reveal(node, "disclosure", 32 + i * 24), block);
  }, true);

  function evidence(panel) {
    if (reducedMotion.matches || document.hidden) return;
    const active = [...running];
    // Paging must not interrupt or double the drawer's opening transition.
    if (panel === modal && active.some(a => a.id === "surface" && a.effect.target === modal)) return;
    const body = panel.querySelector(".evidence");
    const fade = active.find(a => a.id === "evidence" && !a.effect.target.isConnected);
    if (fade) {
      // The markup changed mid-fade. Keep its clock instead of flashing the
      // new amounts back to the starting opacity on every arrow key repeat.
      fade.effect.target = body;
      return;
    }
    play(body, "evidence", [{ opacity: .84 }, {}], 165);
  }

  // Native SVG point interpolation keeps the spread, every monthly vertex and
  // both endpoints in sync. Removing the temporary animation restores the
  // authoritative points immediately, including on a preference change.
  const samples = [0, .2, .4, .6, .8, 1];
  function progress(time, position) {
    // Let earlier months lead later ones. Keep each vertex within its old and
    // new bounds: the curve must not suggest a peak that was never present.
    const t = Math.max(0, Math.min(1, (time - .24 * position) / .76));
    return t * t * (3 - 2 * t);
  }
  function morph(node, from) {
    if (!node || from.length !== node.points.length ||
        running.size + morphs.size >= limit) return;
    const animation = document.createElementNS(node.namespaceURI, "animate");
    if (!animation.beginElement) return;
    animation.setAttribute("attributeName", "points");
    animation.setAttribute("begin", "indefinite");
    const to = Array.from(node.points, p => ({ x: p.x, y: p.y }));
    const first = to[0].x;
    const span = Math.max(...to.map(p => p.x)) - first;
    // The second edge of the shaded band runs backwards; use x, not index.
    const values = samples.map(time => to.map((point, i) => {
      const t = progress(time, span ? (point.x - first) / span : 1);
      const x = from[i].x + (point.x - from[i].x) * t;
      const y = from[i].y + (point.y - from[i].y) * t;
      return x.toFixed(2) + "," + y.toFixed(2);
    }).join(" "));
    animation.setAttribute("dur", "465ms");
    animation.setAttribute("calcMode", "linear");
    animation.setAttribute("values", values.join(";"));
    animation.addEventListener("endEvent", () => {
      morphs.delete(animation);
      animation.remove();
    }, { once: true });
    morphs.add(animation);
    node.append(animation);
    animation.beginElement();
  }

  function plot(root, draw) {
    if (reducedMotion.matches || document.hidden) return draw();
    const plot = root.querySelector("figure");
    const start = plot.getBoundingClientRect();
    const selected = underline(root.querySelector("nav [aria-pressed=true]"));
    const view = plot.querySelector("svg").viewBox.baseVal;
    const sx = view.width ? start.width / view.width : 1;
    const sy = view.height ? start.height / view.height : 1;
    // Read the displayed points, not just the original data. A second click
    // can interrupt a morph while it is still between two series.
    const sources = [...root.querySelectorAll(".trend")].map((line) =>
      Array.from(line.animatedPoints, p => ({ x: p.x * sx, y: p.y * sy })));
    if (!sources.length) {
      sources.push([...root.querySelectorAll(".bar")].map((bar) => {
        const rect = bar.getBoundingClientRect();
        return {
          x: rect.left + rect.width / 2 - start.left,
          y: (bar.matches(".negative") ? rect.bottom : rect.top) - start.top,
        };
      }));
    }
    stop(true);
    draw();
    const end = root.querySelector("figure").getBoundingClientRect();
    for (const series of sources) {
      for (const point of series) {
        point.x += start.left - end.left;
        point.y += start.top - end.top;
      }
    }
    followTab(selected, root.querySelector("nav [aria-pressed=true]"), "chart-tab");
    let first = 0;
    root.querySelectorAll(".columns > g").forEach((group, i) => {
      const left = group.firstElementChild, right = group.lastElementChild;
      const a = sources[0][first];
      first += group.childElementCount;
      const b = sources[0][first - 1];
      if (!a || !b) return;
      const cx = (left.x.baseVal.value + right.x.baseVal.value + right.width.baseVal.value) / 2;
      const axis = base(left);
      // A time range leaves its source line, meets zero, then separates into
      // positive and negative bars. Neither sign overshoots its real value.
      const x = (a.x + b.x) / 2 - .35 * cx;
      const y = (a.y + b.y) / 2 - .035 * axis;
      play(group, "series", [
        { transform: `matrix(.35,0,0,.035,${x},${y})`, opacity: .58, easing: "ease-in-out" },
        { transform: `matrix(1,0,0,.16,0,${.84 * axis})`, offset: .38,
          easing: "cubic-bezier(.15,.65,.25,1)" },
        {},
      ], 335, i * 18, undefined, "linear");
    });
    root.querySelectorAll(".trend").forEach((line, i) =>
      morph(line, sources[i] || sources[0]));
    const band = root.querySelector("polygon");
    if (band) morph(band, sources[0].concat([...(sources[1] || sources[0])].reverse()));
    // The marker is part of each polyline, not a dot driven by a second clock.
    // Wait for that endpoint before connecting the caption to its new scale.
    root.querySelectorAll(".trend").forEach((line) =>
      play(line, "series", [{ opacity: .8 }, {}], 465, 0, undefined, "linear"));
    root.querySelectorAll(".guide").forEach((guide, i) =>
      play(guide, "annotation", [{ opacity: 0 }, {}], 115, 405 + i * 18));
  }

  function zoom(root, before, expanded) {
    // The focus view grows from the actual plot, not the window centre.
    // Clip only the drawing, leaving keyboard, axes controls and hit area live.
    stop(true);
    const plot = root.querySelector("figure");
    const end = plot.getBoundingClientRect();
    const x = Math.sign(before.left - end.left);
    if (expanded) {
      const t = Math.max(0, before.top - end.top);
      const r = Math.max(0, end.right - before.right);
      const b = Math.max(0, end.bottom - before.bottom);
      const l = Math.max(0, before.left - end.left);
      play(plot.querySelector("svg"), "plot-window", [
        { clipPath: `inset(${t}px ${r}px ${b}px ${l}px)`, opacity: .76,
          easing: "cubic-bezier(.21,.62,.22,1)" },
        { clipPath: `inset(${t * .26}px 0 ${b * .26}px 0)`, offset: .48,
          opacity: 1, easing: "ease-out" },
        { clipPath: "inset(0)" },
      ], 335, 0, undefined, "linear");
    } else {
      arrive(plot.querySelector("svg"), "plot-return", x * 18, -8, 0, 265);
    }
  }

  function base(bar) {
    return bar.y.baseVal.value + (bar.matches(".negative") ? 0 : bar.height.baseVal.value);
  }

  function comparison(box, field) {
    if (reducedMotion.matches || !box.isConnected) return;
    stop(true);
    // Follow the changed baseline across to the computed difference.
    const column = field === "CompareFrom" ? 1 : 2;
    const rows = box.querySelector("tbody")?.rows;
    if (!rows) return;
    for (let i = 0; i < Math.min(rows.length, 6); i++) {
      reveal(rows[i].cells[column], "baseline", i * 17);
      reveal(rows[i].cells[3], "difference", 80 + i * 17);
    }
  }

  function bridge(chart, html) {
    if (reducedMotion.matches) {
      chart.innerHTML = html;
      return;
    }
    const bounds = () => [...chart.querySelectorAll(".step b")].map((node) =>
      node.getBoundingClientRect());
    const before = bounds();
    stop(true);
    chart.innerHTML = html;
    const after = bounds();
    chart.querySelectorAll(".step b").forEach((node, i) => {
      const a = before[i], b = after[i];
      if (!a || !b.width || (a.x === b.x && a.width === b.width)) return;
      const dx = a.x - b.x + (a.width - b.width) / 2;
      play(node, "bridge", [
        { transform: `translateX(${dx}px) scaleX(${a.width / b.width})`,
          easing: "cubic-bezier(.19,.62,.22,1)" },
        { transform: `translateX(${dx * .18}px) scaleX(${.82 + .18 * a.width / b.width})`,
          offset: .54, easing: "ease-out" },
        {},
      ], 395, i * 40, undefined, "linear");
      arrive(node.closest(".step").querySelector("strong"), "variance", 0, 7, 85 + i * 40);
    });
  }

  return { measure, marker, zoom, beginChapter, render, command, sheet, theme, evidence, plot,
    comparison, bridge, play, stop, queue };
})();
