"""Measure the sample window, not the desktop. Counts and durations only."""

import json
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from project_auditor import desktop as app

# isort: split
from PySide6.QtCore import QEvent, QEventLoop, QObject, QTimer


class PaintCount(QObject):
    count = 0

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.Paint:
            self.count += 1
        return False


def pause(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


# Sample callback delivery, not merely the nominal vsync timestamp. Stop after
# each finite series. Do not override the OS motion option or disable the GPU.
PROBE = """
window.sampleBurst = (action) => {
    window.sampleResult = null;
    const gaps = [], costs = [];
    let last = 0, next = 0, i = 0;
    function frame() {
        const now = performance.now();
        if (document.hidden) return;
        if (last) gaps.push(now - last);
        else next = now + 120;
        last = now;
        if (i < 18 && now >= next) {
            if (action) {
                const tab = document.querySelectorAll('main [data-do=case]')[
                    [1, 2, 0, 1, 1, 0][i % 6]
                ];
                tab.click();
                if (chosen !== tab.dataset.arg ||
                    document.querySelector('main [data-do=case].active')?.dataset.arg !== chosen)
                    return;
                costs.push(performance.now() - now);
            }
            next = now + 105;
            ++i;
        }
        if (i < 18 || now < next + 500) requestAnimationFrame(frame);
        else window.sampleResult = JSON.stringify({gaps, costs});
    }
    requestAnimationFrame(frame);
};
document.querySelector('[data-do=nav][data-arg="2"]').click();
"""


def measure(w):
    def js(script):
        output = []
        w.browser.runJavaScript(script, output.append)
        for _ in range(250):
            if output:
                return output[0]
            pause(10)
        raise TimeoutError

    deadline = time.monotonic() + 20
    while not js("!!document.querySelector('main h1') && !busy"):
        if time.monotonic() >= deadline:
            raise TimeoutError
        pause(100)
    if not js("state.demo && !document.hidden"):
        raise RuntimeError("The live sample must be visible")
    js(PROBE)
    pause(1500)
    if not js(
        "page === 2 && document.querySelectorAll('main [data-do=case]').length === 3"
    ):
        raise RuntimeError("Missing scenario controls")
    result = {
        "reduced": int(js("reducedMotion.matches")),
        "lean": int(js("document.documentElement.hasAttribute('data-lean')")),
    }
    paints = PaintCount()
    w.focusProxy().installEventFilter(paints)

    def percentiles(name, values):
        values.sort()
        for pct in (50, 95):
            index = (len(values) * pct + 99) // 100 - 1
            result[f"{name}_p{pct}_us"] = round(values[index] * 1000)

    for name in ("static", "burst"):
        paints.count = 0
        js(f"sampleBurst({int(name == 'burst')})")
        pause(2700)
        deadline = time.monotonic() + 12
        while not (raw := js("window.sampleResult")):
            if time.monotonic() >= deadline:
                raise TimeoutError
            pause(100)
        data = json.loads(raw)
        gaps, costs = data["gaps"], data["costs"]
        result[f"{name}_intervals"] = len(gaps)
        result[f"{name}_over25ms"] = sum(t > 25 for t in gaps)
        result[f"{name}_over50ms"] = sum(t > 50 for t in gaps)
        result[f"{name}_paints"] = paints.count
        percentiles(name, gaps)
        if name == "burst":
            if len(costs) != 18:
                raise RuntimeError("Incomplete interaction sequence")
            percentiles("click", costs)
    pause(1000)
    paints.count = 0
    pause(1000)
    result["idle_paints"] = paints.count
    result["idle_effects"] = int(
        js(
            "document.getAnimations().length + document.querySelectorAll('svg animate').length"
        )
    )
    return result


def main():
    qt = app.QApplication([sys.argv[0]])
    app.configure_desktop(qt)
    with TemporaryDirectory() as tmp:
        store = app.QSettings(
            str(Path(tmp) / "probe.ini"), app.QSettings.Format.IniFormat
        )
        app.QSettings = lambda *_: store
        window = app.Window()
        try:
            window.resize(1366, 768)
            window.show()
            result = measure(window)
        finally:
            window.close()
            qt.processEvents()
    with Path(sys.argv[1]).open("x", encoding="ascii") as output:
        json.dump(result, output)


if __name__ == "__main__":
    main()
