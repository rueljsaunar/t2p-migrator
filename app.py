"""T2P Migrator: desktop app that converts Tricentis Tosca tests to a Playwright + pytest project.

    python app.py              start the app
    python app.py --selftest   run the bundled sample through the whole conversion without the
                               window (checks an installation; exit code 0 means it works)
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path


def selftest() -> int:
    from t2p import engine as E
    with tempfile.TemporaryDirectory() as tmp:
        p = E.open_project(E.SAMPLE_IR, Path(tmp))
        p.excluded_paths.clear()
        c = E.check(p)
        r = E.protect(p)
        g = E.generate(p, p.default_out, False)
        ok = c.error_total == 0 and len(g.tests) == 4 and (g.out_dir / "pytest.ini").is_file()
        print(f"selftest: {len(g.tests)} tests generated, {c.error_total} errors, "
              f"{r.total} values protected -> {'OK' if ok else 'FAILED'}")
        return 0 if ok else 1


def main() -> int:
    if "--selftest" in sys.argv:
        return selftest()
    from t2p.window import MainWindow, make_app
    app = make_app(sys.argv)
    win = MainWindow()
    win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
