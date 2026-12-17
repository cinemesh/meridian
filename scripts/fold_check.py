#!/usr/bin/env python3
"""fold_check.py - list the identity keys that a pass over the vault changed.

    python scripts/fold_check.py --vault <dir> --since <commit>

<commit> is the vault commit taken before the pass. Every Markdown note that git shows as changed,
renamed or deleted between it and the files on disk now is looked up by its `type:` at <commit>.
The schema for that type is <LAYOUT["schemas"]>/<type>.yaml as the vault held it at <commit>, so a
pass that edits or deletes a schema does not change what is checked; for a type the vault held no
readable schema for, the plugin's references/schemas/<type>.yaml stands in. Each frontmatter key
the schema marks `immutable`, held by the note at <commit>, must still hold the same value;
otherwise it is one finding, printed as

    <note>\t<key>

where <note> is the vault-relative path without `.md`. A typed note that is gone is one finding,
`<note>\t(deleted)`; one that git sees under a new path is `<new note>\t(renamed from <note>)`,
and its keys are then checked under the new path. A move git has not been told of (the new file is
not added) reads as a deletion. Lines are sorted. A note added since <commit>, or with no schema
for its type, is not checked, and a key set for the first time is not a change. Values are compared
as YAML reads them, so quoting a date does not count.

Exit 0 with or without findings: the nightly logs them and its own result does not change. Exit 1
when git cannot answer (not a repository, unknown commit), 2 on bad arguments.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from datetime import date
from pathlib import Path

import yaml

SCRIPTS = Path(__file__).resolve().parent
sys.path[:0] = [str(SCRIPTS)]
import program_search  # noqa: E402
import vault_layout  # noqa: E402

PLUGIN_SCHEMAS = SCRIPTS.parent / "references" / "schemas"
# A type names a schema file only when it is a plain lower-case word, so no path can be built from it.
TYPE_NAME = re.compile(r"[a-z0-9][a-z0-9_-]*")
DELETED = "(deleted)"
RENAMED = "(renamed from {})"


class GitError(RuntimeError):
    pass


def _schema_copies(vault: Path, commit: str | None, kind: str):
    """(where, raw bytes) for each copy of a type's schema, best first: the vault's at the commit,
    then the plugin's."""
    rel = f"{vault_layout.LAYOUT['schemas']}/{kind}.yaml"
    if commit:
        try:
            yield f"{rel} at {commit[:12]}", _git(vault, "show", f"{commit}:./{rel}")
        except GitError:
            pass  # the vault did not hold it then
    shipped = PLUGIN_SCHEMAS / f"{kind}.yaml"
    if shipped.is_file():
        yield str(shipped), shipped.read_bytes()


def identity_keys(vault: Path, commit: str | None, kind: str) -> set[str] | None:
    """The frontmatter keys the schema for `kind` marks immutable; None when no schema is found."""
    if not TYPE_NAME.fullmatch(kind):
        return None
    for where, raw in _schema_copies(Path(vault), commit, kind):
        try:
            schema = yaml.safe_load(raw.decode("utf-8"))
        except (yaml.YAMLError, UnicodeDecodeError) as exc:
            print(f"fold_check: skipped unreadable schema {where}: {exc}", file=sys.stderr)
            continue
        if not isinstance(schema, dict) or not isinstance(schema.get("fields"), dict):
            print(f"fold_check: skipped schema with no fields: {where}", file=sys.stderr)
            continue
        return {str(k) for k, op in schema["fields"].items() if op == "immutable"}
    return None


def _plain(value):
    """A value as YAML read it, with dates turned back into their ISO text."""
    match value:
        case date():  # a datetime is a date too
            return value.isoformat()
        case list():
            return [_plain(item) for item in value]
        case dict():
            return {str(k): _plain(item) for k, item in value.items()}
    return value


def frontmatter(text: str) -> dict:
    """The note's frontmatter as a dict; empty when it has none or it does not parse."""
    head, *rest = text.lstrip("\ufeff").splitlines() or [""]
    close = next((n for n, line in enumerate(rest) if line.strip() == "---"), None)
    if head.strip() != "---" or close is None:
        return {}
    try:
        parsed = yaml.safe_load("\n".join(rest[:close]))
    except yaml.YAMLError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _git(vault: Path, *args: str) -> bytes:
    r = subprocess.run(["git", "-C", str(vault), "-c", "core.quotepath=false", *args],
                       capture_output=True)
    if r.returncode:
        raise GitError(r.stderr.decode("utf-8", "replace").strip() or f"git {args[0]} failed")
    return r.stdout


def _is_note(rel: str) -> bool:
    return rel.lower().endswith(".md")


def _changes(vault: Path, commit: str):
    """(status letter, path at the commit, path now) for each file changed, renamed or deleted."""
    # Paths relative to the vault, even when the vault sits inside a larger repository. Kept:
    # M modified, T type changed, R renamed (with -M), D deleted. Added files have no "before".
    out = _git(vault, "diff", "--name-status", "-z", "--relative", "-M", "--diff-filter=MTRD",
               commit, "--").decode("utf-8").split("\0")
    fields = iter(filter(None, out))
    for status in fields:
        old = next(fields)
        yield status[0], old, next(fields) if status[0] == "R" else old


def findings(vault: Path, since: str) -> list[tuple[str, str]]:
    """(note, key or marker) for every typed note whose identity a pass touched since `since`."""
    vault = Path(vault)
    try:
        commit = _git(vault, "rev-parse", "--verify", "--quiet", f"{since}^{{commit}}").decode().strip()
    except GitError as exc:
        raise GitError(f"{since} is not a commit in {vault}") from exc
    known: dict[str, set[str] | None] = {}
    hits: list[tuple[str, str]] = []
    for status, old, new in _changes(vault, commit):
        if not _is_note(old):
            continue
        before = frontmatter(_git(vault, "show", f"{commit}:./{old}").decode("utf-8", "replace"))
        kind = str(before.get("type"))
        if kind not in known:
            known[kind] = identity_keys(vault, commit, kind)
        keys = known[kind]
        if keys is None:
            continue
        note = old[:-3]
        if status == "D":
            hits.append((note, DELETED))
            continue
        if status == "R":
            moved = new[:-3] if _is_note(new) else new
            hits.append((moved, RENAMED.format(note)))
            note = moved
        if not (vault / new).is_file():
            continue
        after = frontmatter((vault / new).read_bytes().decode("utf-8", "replace"))
        for key in sorted(keys):
            if key in before and (key not in after or _plain(after[key]) != _plain(before[key])):
                hits.append((note, key))
    return sorted(hits)


def main(args: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="List the identity keys (immutable in the note's "
                                 "schema) that changed in typed notes since a commit, and the typed "
                                 "notes renamed or deleted.")
    ap.add_argument("--vault", required=True, help="the vault folder, inside a git repository")
    ap.add_argument("--since", required=True, help="the commit taken before the pass")
    opts = ap.parse_args(args)
    program_search.pin_program_search(opts.vault)
    try:
        found = findings(Path(opts.vault), opts.since)
    except GitError as exc:
        print(f"fold_check: {exc}", file=sys.stderr)
        return 1
    # UTF-8 bytes whatever the console code page, so a note name never fails to print.
    sys.stdout.buffer.write("".join(f"{note}\t{key}\n" for note, key in found).encode("utf-8"))
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
