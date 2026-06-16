"""
Path-pattern matching utilities for file permission rules.

Port of:
  src/utils/permissions/filesystem.ts  (path helpers and pattern matching)

The TypeScript implementation uses the `ignore` npm package (gitignore semantics)
for file-path rules and os.path / pathlib equivalents for working-directory checks.
This module extracts the three pure-function primitives needed by the permission
pipeline:

  matches_path_pattern(pattern, path) -> bool
  normalize_path(path)               -> str
  is_path_within(path, root)         -> bool
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path, PurePosixPath


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _to_forward_slashes(p: str) -> str:
    """Return *p* with all backslashes replaced by forward slashes."""
    return p.replace("\\", "/")


def _pattern_to_regex(pattern: str) -> re.Pattern[str]:
    """
    Convert a glob pattern (supporting ``*`` and ``**``) to a compiled regex.

    Semantics
    ---------
    ``**``  matches any sequence of characters, including path separators.
            This allows "any number of directory components" as in gitignore.
    ``*``   matches any sequence of characters that does *not* include ``/``.
            This constrains matching to a single path segment.
    ``?``   matches any single character that is not ``/``.
    All other characters are treated as literals.

    Examples
    --------
    ``src/**/*.py``  matches ``src/foo/bar/baz.py``
    ``*.py``         matches ``setup.py`` but not ``src/setup.py``
    ``/tmp/foo``     matches exactly ``/tmp/foo``
    """
    parts: list[str] = []
    i = 0
    while i < len(pattern):
        # Two consecutive stars → match anything (including /)
        if pattern[i : i + 2] == "**":
            parts.append(".*")
            i += 2
        elif pattern[i] == "*":
            # Single star → match anything except /
            parts.append("[^/]*")
            i += 1
        elif pattern[i] == "?":
            parts.append("[^/]")
            i += 1
        else:
            parts.append(re.escape(pattern[i]))
            i += 1

    return re.compile("^" + "".join(parts) + "$")


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def matches_path_pattern(pattern: str, path: str) -> bool:
    """
    Return *True* if *path* matches *pattern*.

    Supported wildcards
    -------------------
    ``**``  any number of path segments (including zero)
    ``*``   any sequence of characters within a single path segment (no ``/``)
    ``?``   any single non-``/`` character

    Exact paths (no wildcards) are compared literally after normalization.

    The comparison is always done with forward slashes so this function is
    platform-agnostic.

    Parameters
    ----------
    pattern:
        A glob pattern, e.g. ``"src/**/*.py"``, ``"*.ts"``, or ``"/tmp/foo"``.
    path:
        The file-system path to test.

    Returns
    -------
    bool
    """
    norm_path = _to_forward_slashes(path).rstrip("/")
    norm_pattern = _to_forward_slashes(pattern).rstrip("/")

    # Fast-path: no wildcards → exact comparison
    if "*" not in norm_pattern and "?" not in norm_pattern:
        return norm_path == norm_pattern

    regex = _pattern_to_regex(norm_pattern)
    return bool(regex.match(norm_path))


def normalize_path(path: str) -> str:
    """
    Return an absolute, normalized form of *path*.

    ``~`` is expanded to the user's home directory.  Relative paths are
    resolved against the current working directory.

    Parameters
    ----------
    path:
        Any filesystem path string.

    Returns
    -------
    str
        Absolute path with redundant separators / ``.`` / ``..`` resolved.
    """
    return os.path.abspath(os.path.expanduser(path))


def is_path_within(path: str, root: str) -> bool:
    """
    Return *True* if *path* is the same as *root* or is contained within it.

    Both paths are first normalized with :func:`normalize_path` so relative
    paths and ``..`` components are handled correctly.

    On macOS the common ``/private/var`` ↔ ``/var`` and
    ``/private/tmp`` ↔ ``/tmp`` symlinks are normalised before comparison so
    that paths obtained from different sources agree.

    Parameters
    ----------
    path:
        The path to test.
    root:
        The directory to test containment within.

    Returns
    -------
    bool
    """
    abs_path = normalize_path(path)
    abs_root = normalize_path(root)

    # macOS: normalise common /private/ symlinks for consistent comparison
    def _mac_norm(p: str) -> str:
        p = re.sub(r"^/private/var/", "/var/", p)
        p = re.sub(r"^/private/tmp(/|$)", r"/tmp\1", p)
        return p

    abs_path = _mac_norm(abs_path)
    abs_root = _mac_norm(abs_root)

    # Ensure the root ends with a separator so "/foo" doesn't match "/foobar"
    root_with_sep = abs_root.rstrip(os.sep) + os.sep

    return abs_path == abs_root or abs_path.startswith(root_with_sep)
