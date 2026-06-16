"""Path bootstrap.

base_claude/ ships as a sibling directory rather than an installed package,
so we splice it onto sys.path on import. Idempotent and side-effect-only.
"""
from __future__ import annotations

import sys
from pathlib import Path

_THIS = Path(__file__).resolve()
_PROTOTYPE_V2 = _THIS.parent.parent.parent  # .../prototype-v2/
_BASE_CLAUDE = _PROTOTYPE_V2 / "base_claude"  # .../prototype-v2/base_claude/

if _BASE_CLAUDE.is_dir():
    _bc = str(_BASE_CLAUDE)
    if _bc not in sys.path:
        sys.path.insert(0, _bc)
