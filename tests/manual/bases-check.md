# Bases: what to check by hand in Obsidian

The tests check that the four Bases are stamped and hold the right views. They cannot check that
Obsidian evaluates the expressions. Do this once on a scratch vault at the gate install, and again
whenever a `references/bases/*.base.template` formula or time filter changes. A test fails if a
formula or a time filter in the templates is missing from this page.

## Set up

1. Build a scratch vault: `python scripts/bootstrap_vault.py --path <scratch> --name Tester`.
2. Add a few notes:
   - a project in Projects with `status: active` and `next_updated: <a date 10 days ago>`;
   - Journal pages: one dated today by its `date` key, one named `<20 days ago>.md` with no
     frontmatter, and one dated 20 days ago by its `date` key whose file you then edit and save
     today.
3. Open the vault in Obsidian (a version with core Bases) and open `Home.md` in reading view.

## Checks

- [ ] Projects, formula `stale_days`:
  `if(next_updated, ((now() - date(next_updated)) / 86400000).floor(), "")`
  The Active view shows 10 for the project. If the column is blank or shows an error, the
  date difference is a duration that does not divide by a number; switch to the duration's
  day count and update the template and this page together.
- [ ] Journal, formula `day`:
  `if(note.date, date(note.date), if(/^\d{4}-\d\d-\d\d/.matches(file.name), date(file.name.slice(0, 10)), file.mtime))`
  The Day column shows the `date` key where there is one, the name's date for the page without
  frontmatter, and never today's date for the page that was only edited today. Check that the
  regex literal and `.matches()` are accepted.
- [ ] Journal, Recent filter: `formula.day > now() - "14 days"`
  Recent lists today's page and leaves out both 20-day-old pages, including the one edited
  today. Check that the duration string `"14 days"` (space, plural unit) is accepted.
- [ ] The bare property shorthand in filters, for example `type == "project"`,
  `status == "active"` and `type != "generated"`: each view lists only the matching notes.
- [ ] Home renders both Base embeds as tables, not as links:
  `![[_system/Bases/Projects.base#Active]]` and `![[_system/Bases/Journal.base#Recent]]`.

## Record

Write the result (pass, or what failed and the fix) in the gate's install notes, with the
Obsidian version.
