"""Drive the app through a whole migration without a display and save a screenshot of each step.

    QT_QPA_PLATFORM=offscreen python tools/drive.py <export.json> <output folder> [light|dark]

Used to check the interface end to end; exits non-zero if any step fails.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402

from t2p.window import MainWindow, make_app  # noqa: E402


def main() -> int:
    ir, out, mode = Path(sys.argv[1]), Path(sys.argv[2]), (sys.argv[3] if len(sys.argv) > 3 else "light")
    out.mkdir(parents=True, exist_ok=True)
    app = make_app(sys.argv[:1])
    win = MainWindow(base_dir=out / "work", dark=(mode == "dark"))
    win.resize(1220, 860)
    win.show()

    def settle(ms: int = 60):
        loop = QEventLoop()
        def poll():
            if win.worker is None:
                loop.quit()
            else:
                QTimer.singleShot(30, poll)
        QTimer.singleShot(ms, poll)
        loop.exec()
        app.processEvents()

    def shot(name: str):
        settle()
        win.grab().save(str(out / f"{mode}-{name}.png"))
        if win.error.isVisible():
            print("ERROR shown on", name, ":", win.error.text.text())
            return False
        return True

    ok = shot("1-source-empty")
    win.pages[0].set_mode("export")
    ok &= shot("1-source-export")
    win.pages[0].set_mode("open")
    win.pages[0].load(ir)
    ok &= shot("1-source")
    for i, name in enumerate(["2-scope", "3-check", "4-protect", "5-generate", "6-results"], start=1):
        if name == "6-results":
            win.pages[4].replace.setChecked(True)      # the work folder may hold an earlier run
        win.b_primary.click()
        settle(150)
        if win.current != i:
            print(f"did not reach step {i} ({name}); at {win.current}")
            return 1
        ok &= shot(name)
        if name == "3-check" and win.pages[2].result.errors:      # take one decision, like a user would
            first = win.pages[2].result.errors[0]["testcase"]
            win.pages[2]._decide(first, "exclude")
            ok &= shot("3-check-resolved")
    g = win.pages[5].g
    print(f"{mode}: generated {len(g.tests)} tests in {g.out_dir}")
    if "--check" in sys.argv:
        win.pages[5]._check()
        settle(500)
        win.log.show()
        ok &= shot("6-results-checked")
        print("check pill:", win.pages[5].check_pill.text())
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
