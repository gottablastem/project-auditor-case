"""Probe only the installed sample's Qt widget. Persist counts, never images."""

import json
import sys
import time
from collections import Counter
from pathlib import Path

from project_auditor import desktop as app
from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtGui import QImage


def check(ok):
    if not ok:
        raise RuntimeError("Project drawer check failed")


def pause(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def evaluate(window, script):
    result = []
    window.browser.runJavaScript(script, result.append)
    for _ in range(250):
        if result:
            return result[0]
        pause(10)
    raise TimeoutError


def sample(window):
    # Not a desktop capture. Only sample inside our own synthetic document,
    # away from the top toolbar, rail, scrollbar and drawer's final footprint.
    img = window.grab().toImage().convertToFormat(QImage.Format.Format_RGB32)
    scale = img.devicePixelRatio()
    data = img.constBits()
    row = img.bytesPerLine()
    return bytes(
        data[y * row + x * 4 + 2]
        for y in range(round(120 * scale), img.height() - 12, 13)
        for x in range(round(92 * scale), img.width() - round(595 * scale), 13)
    )


def wait(w, test):
    deadline = time.monotonic() + 15
    while not evaluate(w, test):
        check(time.monotonic() < deadline)
        pause(35)


def toggle(w, restart):
    wait(w, "!!document.querySelector('[data-do=toggleRail]') && !busy")
    check(
        evaluate(
            w,
            """document.querySelectorAll('[aria-controls=rail]').length === 1 &&
           !rail.querySelector('button:not([data-do=nav])')""",
        )
    )
    if not restart:
        evaluate(w, "$('[data-do=toggleRail]').click()")
    wait(
        w,
        """!savingPref && displayPref('sidebar')==='compact' &&
         !rail.classList.contains('expanded') &&
         $('[data-do=toggleRail]').getAttribute('aria-pressed')==='true'""",
    )
    check(w.bridge.prefs.read()["sidebar"] == "compact")
    if restart:
        evaluate(w, "$('[data-do=toggleRail]').click()")
        wait(
            w,
            """!savingPref && displayPref('sidebar')==='auto' && !railPinned &&
            $('[data-do=toggleRail]').getAttribute('aria-pressed')==='false'""",
        )


def edit(w):
    evaluate(
        w,
        """modal.querySelector('[data-do=tab][data-arg="0"]').click();
        const field = modal.querySelector('[name=investment]');
        field.focus(); field.select()""",
    )
    wait(
        w,
        """document.activeElement === field && field.selectionStart===0 &&
               field.selectionEnd===field.value.length && field.value === '45000'""",
    )
    deadline = time.monotonic() + 4
    while True:
        pause(90)
        image = w.grab().toImage()
        scale = image.devicePixelRatio()
        if all(
            image.pixelColor(round(x * scale), round(y * scale)).name() == "#242426"
            for x in (w.width() - 548, w.width() - 15)
            for y in range(12, w.height() - 12, 8)
        ):
            break
        check(time.monotonic() < deadline)
    evaluate(w, """field.value = '45123'; $('dialog button[type=submit]').click()""")
    wait(w, "!busy && !modal.open && Number(state.project.investment)===45123")
    evaluate(w, "$('.commands [data-do=project]').click()")
    wait(
        w, """modal.open && modal.querySelector('[name=investment]')?.value==='45123'"""
    )
    evaluate(w, "modal.querySelector('[data-do=close]').click()")
    wait(w, "!modal.open && !busy")


def measure(w):
    def js(code):
        return evaluate(w, code)

    deadline = time.monotonic() + 20
    while not js("!!document.querySelector('.commands [data-do=project]') && !busy"):
        check(time.monotonic() < deadline)
        pause(50)
    check(
        js(
            "state.demo && !document.hidden && document.documentElement.dataset.theme==='dark'"
        )
    )
    pause(1000)
    before = sample(w)
    check(len(before) > 400)
    js("""
        $('.commands [data-do=project]').click();
        queueMicrotask(() => {
            const shade = getComputedStyle(modal, '::backdrop');
            window.projectFirst = modal.matches(':modal.drawer') &&
                shade.animationName === 'none' && shade.opacity === '1' &&
                getComputedStyle(modal).opacity === '1' &&
                modal.getAnimations().filter(a => a.id === 'surface').every(a =>
                    a.effect.getKeyframes().every(k => !('opacity' in k)));
        });
    """)
    frames = []
    start = time.monotonic()
    while time.monotonic() - start < 0.65:
        pause(12)
        frames.append(sample(w))
    pause(300)
    first = js("window.projectFirst")
    settled = js("""
        modal.matches(':modal.drawer') && modal.contains(document.activeElement) &&
        getComputedStyle(modal).transform === 'none' &&
        getComputedStyle(modal, '::backdrop').opacity === '1'
    """)
    after = sample(w)
    js("""modal.querySelector('[data-do=tab][data-arg="1"]').click();
        modal.querySelector('[name=b2b]').focus()""")
    pause(550)
    model = js("modal.open && document.activeElement?.name==='b2b'")
    frames.append(sample(w))
    check(first and settled and model and len(frames) >= 3)
    check(all(len(frame) == len(after) == len(before) for frame in frames))
    # Keep only flat paper samples. Discard complete pre-click frames;
    # reject partially dimmed or brightened rectangles over that paper.
    paper, count = Counter(before).most_common(1)[0]
    dim, shaded = Counter(after).most_common(1)[0]
    check(count > len(before) * 0.55 and shaded > len(after) * 0.55 and paper > dim + 8)
    indices = [i for i, p in enumerate(before) if p == paper and after[i] == dim]
    check(len(indices) > len(before) * 0.5)
    peak = 0
    for frame in frames:
        if all(abs(frame[i] - paper) <= 2 for i in indices):
            continue
        peak = max(peak, sum(abs(frame[i] - dim) > 2 for i in indices))
    check(peak <= len(indices) // 100)
    edit(w)
    return {
        "lean": int(js("document.documentElement.hasAttribute('data-lean')")),
        "reduced": int(js("reducedMotion.matches")),
        "frames": len(frames),
        "samples": len(indices),
        "peak_outliers": peak,
        "first": int(first),
        "settled": int(settled),
        "model": int(model),
    }


def main():
    qt = app.QApplication([sys.argv[0]])
    app.configure_desktop(qt)
    # Use one disposable settings file for both processes, never the user's profile.
    output = Path(sys.argv[1])
    restart = sys.argv[2:] == ["--restart"]
    check(restart or len(sys.argv) == 2)
    ini = output.with_suffix(".ini")
    check(ini.exists() == restart)
    store = app.QSettings(str(ini), app.QSettings.Format.IniFormat)
    app.QSettings = lambda *_: store
    w = app.Window()
    try:
        w.setFixedSize(1366, 768)
        w.show()
        if not restart:
            result = measure(w)
        toggle(w, restart)
        store.sync()
    finally:
        w.bridge.dirty = False  # Discard the synthetic project, never a user document.
        w.close()
        qt.processEvents()
    if not restart:
        with output.open("x", encoding="ascii") as f:
            json.dump(result, f)


if __name__ == "__main__":
    main()
