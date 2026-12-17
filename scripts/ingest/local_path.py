"""Local paths an ingest may open: checked as text first, then by where they really lead.

check(raw, what) returns the real path of raw, or raises LocalPathError. Nothing on the file
system is touched until the text passes, so a refused spelling never opens a connection:

  allowed     on Windows an absolute drive-letter path (C:\\dir\\x.pdf or C:/dir/x.pdf);
              elsewhere an absolute path that starts with exactly one /.
  refused     UNC (\\\\host\\share, //host/share, mixed slashes), the device and object
              namespaces (\\\\?\\, \\\\.\\, \\??\\, \\Device\\, \\GLOBAL??\\), a drive-relative
              path (C:x), a rootless one (\\x, /x on Windows), a relative one, a stream name
              (C:\\x.pdf:s), a reserved device name in any component (CON, NUL, COM1, ...) and NUL.

The text is an allowlist, not a list of bad prefixes. Then, in this order:
  1. on Windows the drive must not be a network drive (its type is read from the drive table);
  2. every symbolic link or junction on the way is read, never opened, and where it points must
     pass the same text check (a link to a share is refused before anything follows it);
  3. the real path (os.path.realpath) must pass the text check and the drive check again.

Imports nothing outside the standard library.
"""

from __future__ import annotations

import ntpath
import os
import posixpath
import re
import stat
from pathlib import Path

_DRIVE = re.compile(r"[A-Za-z]:\\")
_LONG = re.compile(r"(?:\\\\\?\\|\\\?\?\\)(?=[A-Za-z]:\\)")  # \\?\C:\ or \??\C:\ from a link
_RESERVED = re.compile(r"(con|prn|aux|nul|conin\$|conout\$|com[0-9\u00b9\u00b2\u00b3]"
                       r"|lpt[0-9\u00b9\u00b2\u00b3])", re.I)
_DRIVE_REMOTE = 4  # GetDriveTypeW
_MAX_LINKS = 32


class LocalPathError(ValueError):
    """A path an ingest must not open."""


def text_refusal(s: str, nt: bool | None = None) -> str:
    """Why s is refused as text, or "" when it passes. Touches nothing."""
    nt = os.name == "nt" if nt is None else nt
    if not isinstance(s, str) or not s:
        return "it is not a non-empty path"
    if "\0" in s:
        return "it holds a NUL character"
    if not nt:
        if not s.startswith("/") or s.startswith("//"):
            return "it is not an absolute local path"
        return ""
    w = s.replace("/", "\\")
    if w.startswith("\\\\") or w.startswith("\\??\\"):
        return "it is a network (UNC) or device path"
    if not _DRIVE.match(w):
        if re.match(r"[A-Za-z]:", w):
            return "it is relative to a drive's current folder (write C:\\...)"
        return "it is not an absolute drive-letter path"
    if ":" in w[2:]:
        return "it names a stream or holds a colon"
    for part in w[3:].split("\\"):
        stem = part.split(".", 1)[0].rstrip(" ")
        if _RESERVED.fullmatch(stem):
            return f"{part!r} is a reserved device name"
    return ""


def _drive_type(root: str) -> int:
    try:
        import ctypes

        return int(ctypes.windll.kernel32.GetDriveTypeW(root))
    except (AttributeError, OSError):
        return 0


def _is_link(path: str) -> bool:
    try:
        st = os.lstat(path)
    except OSError:
        return False
    if stat.S_ISLNK(st.st_mode):
        return True
    return bool(getattr(st, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                if hasattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT") else 0)


def _readlink(path: str):
    try:
        return str(Path(path).readlink())
    except (OSError, ValueError):  # a reparse point that is not a link (a cloud placeholder)
        return None


def _follow(s: str, nt: bool, what: str, is_link, readlink, depth: int = 0) -> None:
    """Read every link on the way to s; refuse one that points where the text check refuses."""
    if depth > _MAX_LINKS:
        raise LocalPathError(f"{what} {s!r} is refused: too many links")
    P = ntpath if nt else posixpath
    sep = "\\" if nt else "/"
    norm = P.normpath(s)  # Windows resolves ".." in a path by its text, before any link
    root = norm[:3] if nt else "/"
    parts = [x for x in norm[len(root):].split(sep) if x]
    cur = root
    for i, part in enumerate(parts):
        cur = cur.rstrip(sep) + sep + part
        if not is_link(cur):
            continue
        target = readlink(cur)
        if target is None:
            continue
        if nt:
            target = _LONG.sub("", target)
            relative = not (target.startswith(("\\", "/")) or re.match(r"[A-Za-z]:", target))
        else:
            relative = not target.startswith("/")
        if relative:
            target = P.join(P.dirname(cur), target)
        why = text_refusal(target, nt)
        if why:
            raise LocalPathError(f"{what} {s!r} is refused: the link {cur!r} points to "
                                 f"{target!r}: {why}")
        rest = sep.join(parts[i + 1:])
        _follow(target.rstrip(sep) + (sep + rest if rest else ""), nt, what, is_link, readlink,
                depth + 1)
        return


def check(raw, what: str = "path", *, nt: bool | None = None, realpath=None, drive_type=None,
          is_link=None, readlink=None) -> str:
    """The real path of raw, after the text, the drive, the links and the real path all pass."""
    nt = os.name == "nt" if nt is None else nt
    try:
        s = os.fspath(raw)
    except TypeError:
        raise LocalPathError(f"{what} must be a path") from None
    if not isinstance(s, str) or not s:
        raise LocalPathError(f"{what} must be a non-empty path")
    why = text_refusal(s, nt)
    if why:
        raise LocalPathError(f"{what} {s!r} is refused: {why}")
    drive_type = drive_type or _drive_type
    if nt and drive_type(s[:2] + "\\") == _DRIVE_REMOTE:
        raise LocalPathError(f"{what} {s!r} is on a network drive")
    _follow(s, nt, what, is_link or _is_link, readlink or _readlink)
    real = (realpath or os.path.realpath)(s)
    why = text_refusal(real, nt)
    if why:
        raise LocalPathError(f"{what} {s!r} leads to {real!r}, which is refused: {why}")
    if nt and drive_type(real[:2] + "\\") == _DRIVE_REMOTE:
        raise LocalPathError(f"{what} {s!r} leads to a network drive")
    return real
