#!/usr/bin/env python
"""F.R.I.D.A.Y. — development and portable entry point.

Run with:  python main.py
"""
from __future__ import annotations

import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))


def _check_python() -> None:
    if sys.version_info < (3, 11):
        raise SystemExit(
            "Friday needs Python 3.11 or newer (found "
            f"{sys.version.split()[0]}). Install a current Python and try again."
        )


if __name__ == "__main__":
    _check_python()
    from friday.app import main

    raise SystemExit(main())
