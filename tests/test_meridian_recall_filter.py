"""The raw-line clutter filter in the recall hook (MERIDIAN_MEM_RECALL_EPISODE_FILTER, on by default,
0 turns it off).

- An episode line loses its sentences that only tell the assistant how to answer ("Just confirm in one line.",
  "Don't create any files.") and its bare acknowledgements ("Done.", "Got it."); "Date:" lines go. An
  acknowledgement that restates something ("Got it: the pool stays at 8.") stays, weighted as chatter as before.
- A raw line that matches one prompt term counts only when it carries a specific (a number, an identifier, a quoted
  string, a name) and the turn it was said in matches another prompt term or names the working folder's project.
- A line whose words are mostly in a matching line with strictly more specifics is its hollow copy (a summary that
  lost the value) and gives way to it.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]


def _write(v, rel, body, day="2026-11-20"):
    p = v / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(f"---\ntype: concept\ndate: {day}\n---\n\n{body}\n", encoding="utf-8")


def _episode(v, day, sid, body):
    p = v / "Episodes" / f"{day}-{sid[:8]}.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(f'---\ntype: episode\ndate: {day}\nsession: "{sid}"\n---\n\n## Session {day}\n\n{body}\n',
                 encoding="utf-8")


@pytest.fixture()
def vault(tmp_path):
    v = tmp_path / "vault"
    v.mkdir()
    for i in range(36):  # above MIN_NOTES_FOR_IDF_GATE, so the IDF gate is active
        _write(v, f"Notes/Note {i}.md", f"weekly work item {i}: meetings, reviews and planning")
    _episode(v, "2026-10-02", "e1e1e1e1-0000", "\n".join([
        "Date: 2026-10-01",
        "User: the gravelfin importer always retries three times with a backoff of 40 seconds. "
        "Just confirm in one line. Don't create any files.",
    ]))
    return v


def _run(vault, prompt, tmp_path, filt=None, cwd=None):
    env = {**os.environ, "MERIDIAN_MEM_VAULT_PATH": str(vault), "MERIDIAN_MEM_RECALL_ENABLED": "1",
           "MERIDIAN_MEM_INDEX": "1", "MERIDIAN_MEM_INDEX_DIR": str(tmp_path / "idx"), "MERIDIAN_MEM_EMBED": "0",
           "PYTHONIOENCODING": "utf-8", "MERIDIAN_MEM_RECALL_CARD": "0"}
    env.pop("MERIDIAN_MEM_RECALL_EPISODE_FILTER", None)
    if filt is not None:
        env["MERIDIAN_MEM_RECALL_EPISODE_FILTER"] = filt
    folder = cwd or tmp_path
    p = subprocess.run([sys.executable, str(REPO / "hooks" / "obsidian-recall.py")],
                       input=json.dumps({"prompt": prompt, "transcript_path": "", "cwd": str(folder)}), env=env,
                       cwd=str(folder), capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout)["hookSpecificOutput"]["additionalContext"] if p.stdout.strip() else ""


PROMPT = "Configure the gravelfin importer retry settings."


def test_directive_sentences_leave_the_raw_line_and_the_fact_stays(vault, tmp_path):
    off = _run(vault, PROMPT, tmp_path, "0")
    assert "create any files" in off  # the switch turns the filter off: the line as before
    out = _run(vault, PROMPT, tmp_path)
    assert "40 seconds" in out
    assert "one line" not in out and "create any files" not in out


def test_a_date_line_is_not_injected(vault, tmp_path):
    # Once, "Write a Python script that renames photos by their EXIF date." got "Date: 2026-12-03".
    prompt = "Write a script that renames photos by their capture date."
    assert "2026-10-01" in _run(vault, prompt, tmp_path, "0")
    assert "2026-10-01" not in _run(vault, prompt, tmp_path)


def test_a_bare_acknowledgement_sentence_goes_and_the_rest_of_the_line_stays(vault, tmp_path):
    _episode(vault, "2026-10-06", "a6a6a6a6-0000",
             "Assistant: Done. The gravelfin importer crash was a race in the 7-day cache.")
    prompt = "Why did the gravelfin importer crash?"
    # Before: the line opens with "Done", is weighted as chatter and loses to the retry line.
    assert "race in the 7-day cache" not in _run(vault, prompt, tmp_path, "0")
    out = _run(vault, prompt, tmp_path)
    assert "race in the 7-day cache" in out
    assert "Done." not in out


def test_an_acknowledgement_that_restates_is_kept_as_before(vault, tmp_path):
    _episode(vault, "2026-10-07", "a7a7a7a7-0000",
             "Assistant: Got it: the tarnwick exporter worker pool stays at 8.")
    out = _run(vault, "Size the tarnwick exporter worker pool.", tmp_path)
    assert "worker pool stays at 8" in out


def test_a_raw_line_sharing_one_word_and_no_specific_is_not_a_match(vault, tmp_path):
    _episode(vault, "2026-10-09", "a9a9a9a9-0000", "User: so powerful yet so simple, that gravelfin.")
    haiku = "Give me a simple haiku about autumn."
    assert "so powerful" in _run(vault, haiku, tmp_path, "0")  # the plain rule: one shared word is a match
    assert "so powerful" not in _run(vault, haiku, tmp_path)


def test_a_one_term_line_needs_its_turn_to_match_another_prompt_term_or_the_project(vault, tmp_path):
    # Two sessions; in each, the line with the value matches one prompt term ("availability").
    _episode(vault, "2026-10-11", "b1b1b1b1-0000",
             "User: notes for the vendor service.\nOur SLO is 99.5% monthly availability.")
    _episode(vault, "2026-10-12", "c2c2c2c2-0000",
             "User: quillmere retro notes.\nThe dashboards show 99.9% availability.")
    prompt = "Write the availability section of the service doc."
    neutral = tmp_path / "proj" / "kettlebrook"
    project = tmp_path / "proj" / "quillmere"
    for d in (neutral, project):
        d.mkdir(parents=True)
    off = _run(vault, prompt, tmp_path, "0", cwd=neutral)
    assert "99.5%" in off and "99.9%" in off
    # The first line's turn also holds "service", another prompt term: a match in any folder. The second's turn
    # names only quillmere: no match in a folder of another name, a match in the quillmere folder.
    out = _run(vault, prompt, tmp_path, cwd=neutral)
    assert "99.5%" in out and "99.9%" not in out
    assert "99.9%" in _run(vault, prompt, tmp_path, cwd=project)


def test_a_hollow_line_gives_way_to_the_line_that_kept_the_value(vault, tmp_path):
    _write(vault, "Knowledge/Gravelfin importer.md",
           "- The gravelfin importer always retries with a backoff, configured in the importer settings.")
    _episode(vault, "2026-10-03", "d3d3d3d3-0000",
             "User: The gravelfin importer retries with a backoff of 40 seconds, configured in the importer settings.")
    prompt = "Where is the gravelfin importer backoff configured?"
    off = _run(vault, prompt, tmp_path, "0")
    assert "always retries with a backoff" in off and "40 seconds" not in off
    out = _run(vault, prompt, tmp_path)
    assert "40 seconds" in out
    assert "always retries with a backoff" not in out


# ---- edges ----------------------------------------------------

def _hook():
    import importlib.util
    spec = importlib.util.spec_from_file_location("recall_hook_filter", REPO / "hooks" / "obsidian-recall.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


ANSWER_FORMAT = ["Just confirm you've got this, in one line.", "Don't create any files.",
                 "One-line acknowledgement please, no files.", "Acknowledge in one line, no files.",
                 "Just confirm in one line.", "Answer briefly.", "Reply in one line, please."]
USER_RULES = ["Don't edit files under the zephyrine vendor folder by hand; the vendor-sync script owns them.",
              "Respond to zephyrine P1 pages within 15 minutes, and page Priya after 30.",
              "No files over 100 MB go into the zephyrine repo, use LFS for the fixtures.",
              "Reply-to address is ops@example.com.", "Confirm with Priya before any prod deploy.",
              "One-line commit subjects, max 72 chars.", "Don't change anything in prod without a ticket.",
              "Answer the phone in Polish for Wis\u0142a calls.", "Acknowledge every incident in the #ops channel."]


def test_only_answer_format_instructions_count_as_directives():
    h = _hook()
    assert [s for s in ANSWER_FORMAT if not h._answer_format(s)] == []
    assert [s for s in USER_RULES if h._answer_format(s)] == []


@pytest.mark.parametrize("rule,prompt,needle", [
    ("Don't edit files under the zephyrine vendor folder by hand; the vendor-sync script owns them.",
     "Can I patch the zephyrine vendor files directly?", "vendor-sync script"),
    ("Respond to zephyrine P1 pages within 15 minutes, and page Priya after 30.",
     "How fast must we answer zephyrine P1 pages?", "15 minutes"),
    ("No files over 100 MB go into the zephyrine repo, use LFS for the fixtures.",
     "Where do large zephyrine test fixtures go?", "LFS"),
])
def test_a_user_rule_said_as_a_directive_is_injected(vault, tmp_path, rule, prompt, needle):
    _episode(vault, "2026-10-21", "c1c1c1c1-0000", "User: " + rule)
    assert needle in _run(vault, prompt, tmp_path, "0")
    assert needle in _run(vault, prompt, tmp_path)


@pytest.mark.parametrize("folder", ["quill-mere", "quill.mere", "quill_mere"])
def test_a_hyphenated_dotted_or_underscored_project_name_counts(vault, tmp_path, folder):
    _episode(vault, "2026-10-12", "c2c2c2c2-0000",
             f"User: {folder} retro notes.\nThe dashboards show 99.9% availability.")
    prompt = "Write the availability section of the service doc."
    project = tmp_path / "proj" / folder
    project.mkdir(parents=True)
    assert "99.9%" in _run(vault, prompt, tmp_path, cwd=project)


def test_named_matches_names_across_separators():
    h = _hook()
    for text, name in [("tide-table retro notes.", "tidetable"), ("the acme-orchestrator worker", "acmeorchestrator"),
                       ("in q7.filter today", "q7filter"), ("quill_mere notes", "quillmere"),
                       ("notes for larkspur.", "larkspur")]:
        assert h._named(text, {name}), (text, name)
    assert not h._named("a tide report", {"tidetable"})


def test_a_hollow_line_stays_when_the_line_that_beats_it_is_not_injected(tmp_path):
    v = tmp_path / "vault"
    for i in range(36):
        _write(v, f"Notes/Note {i}.md", f"weekly work item {i}: meetings, reviews and planning")
    _write(v, "Knowledge/Gravelfin importer.md",
           "- The gravelfin importer backoff is always configured by the platform team, never by hand.\n\n"
           "- The gravelfin importer always retries with a backoff, configured in the importer settings.")
    _write(v, "Knowledge/Gravelfin review.md", "- Gravelfin importer backoff changes are always configured after a review.")
    _episode(v, "2026-10-03", "d3d3d3d3-0000",
             "User: The gravelfin importer retries with a backoff of 40 seconds, configured in the importer settings.")
    prompt = "Where is the gravelfin importer backoff configured?"
    assert "configured in the importer settings" in _run(v, prompt, tmp_path, "0")
    assert "configured in the importer settings" in _run(v, prompt, tmp_path)


def test_a_long_line_is_not_the_hollow_copy_of_a_short_one(vault, tmp_path):
    _write(vault, "Projects/Halvard.md", "- Postgres on halvard staging listens on the usual port, database "
           "halvard_stage, user halv_app, never the superuser, migrations need two approvals")
    _episode(vault, "2026-10-07", "e7e7e7e7-0000", "User: halvard Postgres staging port 6543 database halvard_stage user halv_app")
    out = _run(vault, "Which database and user does halvard staging use, and who can run migrations?", tmp_path)
    assert "never the superuser" in out
    h = _hook()
    short, long_ = h._words("halvard Postgres staging port 6543 database"), h._words(
        "Postgres on halvard staging listens on the usual port, database halvard_stage, never the superuser")
    assert h._contained(short, long_) and not h._contained(long_, short)


def test_key_value_list_items_stay_in_their_speaker_turn(vault, tmp_path):
    _episode(vault, "2026-10-05", "f5f5f5f5-0000", "User: where does the brindlecove staging database live?\n"
             "Assistant: Here it is:\n- Host: brindle-stage.internal\n- Port: 6543\n- Name: brindle_stage")
    assert "6543" in _run(vault, "What port is brindlecove on?", tmp_path)


def test_a_short_fact_after_an_acknowledgement_is_not_bare():
    h = _hook()
    for s in ["Noted: use pnpm.", "Thanks, we use pnpm.", "Understood, never force-push.", "OK, ship it Friday.",
              "Done, merged to main."]:
        assert not h._bare_ack(s), s
    for s in ["Done.", "Got it, thanks!", "Noted.", "Sounds good to me.", "Okay, will do."]:
        assert h._bare_ack(s), s


def test_one_definition_of_a_specific_counts_caps_identifiers_and_unicode_names():
    h = _hook()
    assert "quill_" in h._specifics("All our env vars use the QUILL_ prefix.")
    assert "\u00f8yvind" in h._specifics("the sendletter goes to \u00d8yvind every Friday morning.")
    assert "api" in h._specifics("Every client sends the API version header.")
    assert not h._specifics("So powerful yet so simple.")


def test_a_caps_prefix_counts_as_the_specific_of_a_one_term_line(vault, tmp_path):
    _episode(vault, "2026-10-13", "a3a3a3a3-0000", "User: notes for the vendor service.\nAll our env vars use the QUILL_ prefix.")
    assert "QUILL_ prefix" in _run(vault, "Create the env file for the service.", tmp_path)


def test_the_pronoun_i_is_not_a_name():
    h = _hook()
    assert not h._specifics("The snow was amazing and I had a lot of fun.")
    assert not h._specifics("Yesterday I'm sure we said so.")


def test_a_long_hollow_line_still_gives_way_when_its_other_words_are_empty(vault, tmp_path):
    # DEV lossy 1+pad d16: the summary kept "errors are reported to the project" inside a longer hollow sentence; the
    # episode's short line has the value. b's words are in a (not a's in b), so b goes first and a, its duplicate, goes.
    _write(vault, "Knowledge/Sessions/Session ab12.md",
           "- [[quillmere]]**: Observability setup: metrics go out through with the, and errors are reported to the project.")
    _episode(vault, "2026-10-14", "ab12ab12-0000", "User: notes for quillmere.\nErrors are reported to the Sentry project quillmere-api.")
    out = _run(vault, "Wire error reporting into the startup of quillmere.", tmp_path)
    assert "Sentry project quillmere-api" in out
    assert "metrics go out through with the" not in out


def test_hollow_rule_helpers_on_the_celery_example():
    h = _hook()
    a = ("x", "Background jobs run on with as the broker.")
    b = ("y", "Background jobs run on Celery with Redis as the broker.")
    assert h._contained(h._words(a[1]), h._words(b[1]))
    assert h._specifics(a[1]) < h._specifics(b[1])


def test_an_answer_shares_the_question_terms_but_not_its_project_name(vault, tmp_path):
    # DEV fresh: "Explain TCP and UDP in two paragraphs" asked in the project folder got the assistant's recap
    # "... billing/ changes need two reviewers ..." because the user's turn before it named the project.
    _episode(vault, "2026-10-15", "cd34cd34-0000", "User: Quillmere team conventions from the planning meeting.\n"
             "Assistant: Recorded: billing/ changes need two reviewers, deploys on Tuesdays.")
    project = tmp_path / "proj" / "quillmere"
    project.mkdir(parents=True)
    assert "two reviewers" not in _run(vault, "Explain the difference between TCP and UDP in two paragraphs.", tmp_path, cwd=project)
    assert "two reviewers" in _run(vault, "How many reviewers do quillmere billing changes need?", tmp_path, cwd=project)
