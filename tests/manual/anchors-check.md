# Turn anchors: what to check by hand in Obsidian

The capture tests check that every turn of an Episode ends with a block id on its own line
(`^t1`, `^t2`, ...), that the numbers continue across appends and next-day appends, and that each id
stands after a blank line and a block. They cannot check that Obsidian resolves a link to one. Do this
once on a scratch vault at the gate install, and again if the way capture writes an anchor changes.

## Set up

1. Make a scratch vault folder (not the real vault) with `Sources/Episodes/` in it. Use the layout's
   current folder names (`scripts/vault_layout.py`).
2. Write an Episode into it with a scratch capture home, from a transcript of your own that holds a
   user turn, an assistant turn with a tool call, a list and a code block:
   `MERIDIAN_MEM_CAPTURE_HOME=<scratch home> MERIDIAN_MEM_VAULT_PATH=<scratch vault> MERIDIAN_MEM_CAPTURE_PROJECTS=<scratch projects>`
   then dot-source `windows/capture/brain-capture.ps1 -Lib` and call `Invoke-Capture <transcript> manual`.
   A transcript with 3 or more user turns also makes one model call. To keep it off the real `claude`, set
   `MERIDIAN_MEM_CAPTURE_CLAUDE` to `windows/capture/tests/fake-claude.cmd` (and `FAKE_CLAUDE_OUT` to a text file
   holding one line); otherwise expect one real call.
   Append more turns to the transcript the next day (or edit the timestamps) and capture again.
3. Add a note in the scratch vault that links to turns:
   `[[Sources/Episodes/<file>#^t3]]`, one for a turn in each section, and the last turn.
4. Open the scratch vault in Obsidian.

## Checks

- [ ] In reading view, each link opens the Episode at the turn it names, not at the top of the file.
- [ ] Typing `[[Sources/Episodes/<file>#^` in the editor lists the ids, one per turn, with no
  duplicate and no gap.
- [ ] A turn that ends in a list or a code block: its link highlights the whole list or code block.
- [ ] A turn made of several paragraphs: its link highlights the last paragraph (the id sits after
  it), which is expected.
- [ ] A link to the first turn of the second section resolves to the number after the last turn of
  the first section.
- [ ] The Episode adds no unresolved link: in Obsidian's unresolved-links view (or the graph with
  "Show orphans" and unresolved links on), the Episode is not the source of any ghost note. The same check
  from a shell: `python scripts/vault_health.py --path <scratch vault>` lists no `Wanted Note` that names an
  Episode. The preamble's example citation is inline code, so it must not count.

## Notes on the numbering

- Ids come from the file's highest id, so if the last turns are deleted by hand, the next append reuses
  their numbers and an old link then points at a new turn. Do not delete turns from an Episode.
- A file written before anchors existed has no ids: its first new turn is `^t1`.

## Record

Write the result (pass, or what failed) in the gate's install notes, with the Obsidian version.
