"""A note as one piece of text: load it as it is stored, store it whole or not at all.

`load_note` gives the stored text with its byte order mark and its line endings, so a caller that changes one line
and stores the rest leaves every other byte alone. `store_note` writes a spare file beside the note and renames
it over the note: a reader finds the old note or the new one, and after a failure the old one is still there and
the spare file is gone. Told what the note `was`, it refuses (NoteChanged) when the file holds anything else by
now, so an edit never covers a change somebody made meanwhile. Standard library only.
"""

from __future__ import annotations

import contextlib
import os
import secrets
import shutil
from pathlib import Path

__all__ = ["ANYTHING", "NoteChanged", "load_note", "store_note"]

ANYTHING = object()  # what a note may have been when the caller does not care


class NoteChanged(Exception):
    """The file no longer holds what the caller took it to hold."""


def load_note(path) -> str | None:
    """The note's text, or None when there is no such file, it cannot be read or it is not UTF-8."""
    with contextlib.suppress(OSError, UnicodeDecodeError):
        return Path(path).read_bytes().decode("utf-8")
    return None


def store_note(path, text: str, was=ANYTHING) -> None:
    """Make `text` the whole note. `was`: the text it must hold until then, or None when it must not exist yet."""
    note = Path(path)

    def still_as_it_was() -> None:
        if was is ANYTHING:
            return
        try:
            now = note.read_bytes()
        except FileNotFoundError:
            now = None
        if now != (None if was is None else was.encode("utf-8")):
            raise NoteChanged(f"{note} holds something else by now")

    still_as_it_was()
    spare = note.with_name(f".{note.name}.{secrets.token_hex(4)}.tmp")
    try:
        with spare.open("xb") as out:
            out.write(text.encode("utf-8"))
            out.flush()
            os.fsync(out.fileno())
        with contextlib.suppress(FileNotFoundError):
            shutil.copymode(note, spare)
        still_as_it_was()  # once more: the write took time
        spare.replace(note)
    finally:
        spare.unlink(missing_ok=True)
