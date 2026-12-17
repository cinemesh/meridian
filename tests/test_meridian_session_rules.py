"""Which sessions are never captured, recalled into or allowed to start a pass is the user's setting.

`<capture home>/session-exclude-patterns.txt` (the plugin ships none, so nothing is excluded), one rule a line, `#`
comments:
- `first:<regex>` or a bare line: the session's first real user message matches, so the session is excluded; any later
  user turn that matches is dropped;
- `agent:<regex>`: the session's agent setting matches, so it is excluded;
- `keep-agent:<regex>`: the agent setting matches, so it is never excluded (and may start a pass);
- `strip:<regex>`: matching text is removed from every user turn;
- `env:<NAME>`: while NAME is set, a session may start a pass only once a rule has shown it is kept.

Regexes are limited to the part .NET and Python `re` read the same way. A rule outside it, or a file that exists but
cannot be read, fails closed. The PowerShell capture (Get-SessionRule, Remove-StrippedText) and the recall hook
(session_rule, strip_session_text) give the same answer on every fixture here.

The fixture rules (`windows/capture/tests/fixtures/session-exclude-patterns.txt`) are an invented example: the
sessions of a made-up orchestrator, Acme, whose workers are excluded and whose coordinator is kept.
"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
FIXTURES = REPO / "windows" / "capture" / "tests" / "fixtures"
RULES = FIXTURES / "session-exclude-patterns.txt"
PS = shutil.which("powershell")
PROMPT = "what should cleanupPeriodDays be set to"


def _hook():
    spec = importlib.util.spec_from_file_location("recall_hook_rules", REPO / "hooks" / "obsidian-recall.py")
    hook = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(hook)
    return hook


def _user(text, **kw):
    return {"type": "user", "message": {"role": "user", "content": text}, **kw}


def _agent(name):
    return {"type": "agent-setting", "agentSetting": name}


BRIEF = "Acme task card: build the parser and report back."
JOB = "[acme job 12] Tidy the release notes."
NOTICE = "[acme] 2 new messages"
WORKER = "acme-orchestrator:worker-1"
COORDINATOR = "acme-orchestrator:coordinator"

# (name, transcript lines, what the code says with the example rules)
CASES = [
    ("ordinary", [_user("hello there, working on retention")], None),
    ("no-user-turn", [{"type": "mode", "mode": "normal"}], None),
    ("brief-after-reminder", [_user("<system-reminder>x</system-reminder>"), _user(BRIEF)], "excluded"),
    ("job-prompt", [_user(JOB)], "excluded"),
    ("brief-then-more", [_user(BRIEF), _user("ok go on with it please")], "excluded"),
    ("worker-agent", [_agent(WORKER), _user("review the thing")], "excluded"),
    ("coordinator-agent", [_agent(COORDINATOR), _user("what is the state of the ledger")], "kept"),
    ("coordinator-variant", [_agent(COORDINATOR + "-2"), _user("plan the week")], "kept"),
    ("coordinator-then-brief", [_agent(COORDINATOR), _user(BRIEF)], "kept"),
    ("brief-after-real-turn", [_user("start on the lock tests"), _user(BRIEF)], None),
    ("notice-led", [_user(NOTICE), _user("then merge it")], None),
    ("brief-in-text-block", [_user([{"type": "text", "text": JOB}])], "excluded"),
    ("meta-brief-then-real", [_user(BRIEF, isMeta=True), _user("look at the logs")], None),
    ("sidechain-brief-then-real", [_user(BRIEF, isSidechain=True), _user("look at the logs")], None),
    ("agent-after-first-turn", [_user("hello there"), _agent("acme-orchestrator:reviewer")], "excluded"),
    ("reviewer-near-miss", [_agent("acme-orchestrator:reviewer-2"), _user("hello there")], None),
    ("caveat-then-brief", [_user("Caveat: the messages below"), _user(JOB)], "excluded"),
    ("interrupted-then-brief", [_user("[Request interrupted by user]"), _user(BRIEF)], "excluded"),
    ("tool-result-brief-then-real",
     [_user([{"type": "tool_result", "tool_use_id": "t", "content": BRIEF}]), _user("look at the logs")], None),
    ("indented-brief", [_user("   " + BRIEF)], "excluded"),
    ("other-agent", [_agent("general-purpose"), _user("hello there")], None),
    ("empty-agent", [_agent(""), _user("hello there")], None),
]
FIXTURE_FILES = [("session-coordinator.jsonl", "kept"), ("session-acme-worker.jsonl", "excluded"),
                 ("session-cli.jsonl", None), ("session-sdk.jsonl", None)]

STRIP = [
    ("ok\n[acme] 1 new message, read it\nthen merge", "ok\nthen merge"),
    ("[acme] 3 new messages. Run `acme inbox`.", ""),
    ("  [acme] 2 new messages waiting", ""),
    (BRIEF + " ACME-BRIEF", ""),
    (JOB, ""),
    ("start on the lock tests", "start on the lock tests"),
    ("[acme] 10 new messagesX", "[acme] 10 new messagesX"),
    ("tell them: [acme] 1 new message", "tell them: [acme] 1 new message"),
    ("HUMAN-2 got\n[acme] 1 new message, read it.", "HUMAN-2 got"),
]

VALID = ["first:^You are", "^a bare line", "agent:^x-", "keep-agent:^y", "First:^case of the prefix",
         r"strip:(?m)^[ \t]*a\d+ (b )?c\b[^\n]*(\n|$)", "env:SOME_VAR_1", "(?i)foo", "(?m)(?i)x", "(?im)x",
         "a{2,3}", "a{2,}", "a{2}", "(?:ab)?", "[a-z]+", r"\.", "a*?", r"[\w.-]+", "x|y", "first: ^spaced",
         "(ab)?c", r"\$\{x\}", "a.b",
         # One unbounded repeat, or a strip: rule (capture times those out; recall never runs them)
         "first:^You are .*Acme", r"first:\d{1,4}-\d{1,4} .*x", r"strip:\s*\s*\s*x", "strip:.*a.*b",
         "keep-agent:" + "a?" * 16]
INVALID = ["first:(?<=a)b", "(?<n>a)", "(?P<n>a)", "(?>a)", "a*+", "a++", r"\p{L}", "(a+)+$", "(a|aa)*",
           "((a|b))+", r"(a)\1", "a{,3}", "[a-[b]]", "[[:alpha:]]", "(", ")", "first:", "env:1BAD", "env:",
           "env:A B", "x(?i)y", r"\Z", "a**", "{", "a{2", "}", "]", "*a", "[]", "(?=a)", "(?!a)", "(?#c)",
           "[a--b]", "[a&&b]", r"\x41", "\\" + "u0041", r"\k<n>", r"\A", r"\z", r"\G", "(?s).", "(?x)a", "agent:",
           "keep-agent:", "strip:",
           # Too many ways to match for a rule recall runs (two unbounded repeats, or too many
           # ? {m,n} and | together): polynomial backtracking that Python cannot time out
           r"first:\s*\s*\s*x", ".*a.*b", r"\d+ \w+", "agent:x+y+", "keep-agent:" + "a?" * 17,
           "agent:" + "".join(f"({a}|{b})" for a, b in zip("acegikmoqsuwy0246", "bdfhjlnprtvxz1357")),
           r"first:\d{1,1000}\d{1,1000}x"]


def _write_transcript(path, lines):
    path.write_text("\n".join(json.dumps(x, separators=(",", ":")) for x in lines) + "\n", encoding="utf-8")
    return path


@pytest.fixture()
def rules_home(tmp_path, monkeypatch):
    home = tmp_path / "caphome"
    home.mkdir()
    shutil.copy(RULES, home / "session-exclude-patterns.txt")
    monkeypatch.setenv("MERIDIAN_MEM_CAPTURE_HOME", str(home))
    return home


@pytest.fixture()
def transcripts(tmp_path):
    d = tmp_path / "t"
    d.mkdir()
    out = []
    for name, lines, want in CASES:
        out.append((str(_write_transcript(d / f"{name}.jsonl", lines)), want))
    for name, want in FIXTURE_FILES:
        out.append((str(FIXTURES / name), want))
    out.append((str(d / "missing.jsonl"), None))
    return out


# ---- Python: classification, strip, rule syntax ----------------------------------------------------------------

def test_the_example_rules_classify_every_case(rules_home, transcripts):
    hook = _hook()
    rules = hook.load_session_rules()
    assert not rules.failed and rules.invalid == []
    for path, want in transcripts:
        got = hook.session_rule(path, rules)
        assert got == want, (path, got)


def test_with_no_file_nothing_is_excluded_or_stripped(tmp_path, monkeypatch, transcripts):
    monkeypatch.setenv("MERIDIAN_MEM_CAPTURE_HOME", str(tmp_path / "no-home"))
    hook = _hook()
    rules = hook.load_session_rules()
    assert not rules.failed and not rules.any
    for path, _ in transcripts:
        assert hook.session_rule(path, rules) is None, path
    for text, _ in STRIP:
        assert hook.strip_session_text(text, rules) == text.strip()


def test_the_strip_rule_removes_a_notice_line_from_a_kept_turn(rules_home):
    hook = _hook()
    rules = hook.load_session_rules()
    for text, want in STRIP:
        assert hook.strip_session_text(text, rules) == want, text


def test_rule_syntax_subset(tmp_path, monkeypatch):
    hook = _hook()
    for line in VALID:
        assert hook.session_rule_problem(line) == "", line
    for line in INVALID:
        assert hook.session_rule_problem(line), line


def test_an_unreadable_file_fails_closed(tmp_path, monkeypatch, transcripts):
    home = tmp_path / "caphome"
    (home / "session-exclude-patterns.txt").mkdir(parents=True)  # exists, cannot be read as a file
    monkeypatch.setenv("MERIDIAN_MEM_CAPTURE_HOME", str(home))
    hook = _hook()
    rules = hook.load_session_rules()
    assert rules.failed and rules.unreadable
    for path, _ in transcripts:
        assert hook.session_rule(path, rules) == "excluded", path
    assert hook.strip_session_text("an ordinary turn", rules) == ""


@pytest.mark.parametrize("bad", ["first:(a+)+$", "agent:(?<=x)y", "env:not a name"])
def test_a_rule_outside_the_subset_fails_closed(tmp_path, monkeypatch, transcripts, bad):
    home = tmp_path / "caphome"
    home.mkdir()
    (home / "session-exclude-patterns.txt").write_text(RULES.read_text(encoding="utf-8") + bad + "\n",
                                                       encoding="utf-8")
    monkeypatch.setenv("MERIDIAN_MEM_CAPTURE_HOME", str(home))
    hook = _hook()
    rules = hook.load_session_rules()
    assert rules.failed and len(rules.invalid) == 1 and bad in rules.invalid[0]
    for path, _ in transcripts:
        assert hook.session_rule(path, rules) == "excluded", path


def test_utf16_and_crlf_files_are_read(tmp_path, monkeypatch, transcripts):
    home = tmp_path / "caphome"
    home.mkdir()
    text = RULES.read_text(encoding="utf-8").replace("\n", "\r\n")
    (home / "session-exclude-patterns.txt").write_bytes(b"\xff\xfe" + text.encode("utf-16-le"))
    monkeypatch.setenv("MERIDIAN_MEM_CAPTURE_HOME", str(home))
    hook = _hook()
    rules = hook.load_session_rules()
    assert not rules.failed
    assert [hook.session_rule(p, rules) for p, _ in transcripts] == [n for _, n in transcripts]


# ---- PowerShell and Python agree on every fixture ----------------------------------------------------------------

def _ps(script, home, tmp_path):
    ps = (
        "$ErrorActionPreference='Stop'; "
        f"$env:USERPROFILE='{tmp_path}'; $env:MERIDIAN_MEM_CAPTURE_HOME='{home}'; "
        f". '{REPO / 'windows' / 'capture' / 'brain-capture.ps1'}' -Lib; " + script
    )
    p = subprocess.run([PS, "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps],
                       capture_output=True, text=True, encoding="utf-8", timeout=180)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def _ps_all(home, tmp_path, paths, texts, lines):
    src = tmp_path / "in.json"
    src.write_text(json.dumps({"paths": paths, "texts": texts, "lines": lines}), encoding="utf-8")
    return _ps(
        f"$in = [IO.File]::ReadAllText('{src}', [Text.UTF8Encoding]::new($false)) | ConvertFrom-Json; "
        "$r = Get-SessionRules; "
        "$o = [ordered]@{ failed = [bool]$r.Failed; "
        "  rules = @(@($in.paths) | ForEach-Object { $x = Get-SessionRule ([string]$_) $r; if ($x) { $x } else { 'none' } }); "
        "  strip = @(@($in.texts) | ForEach-Object { Remove-StrippedText ([string]$_) $r }); "
        "  problems = @(@($in.lines) | ForEach-Object { [bool](Get-SessionRuleProblem ([string]$_)) }) }; "
        "ConvertTo-Json -InputObject $o -Compress -Depth 4", home, tmp_path)


def _py_all(paths, texts, lines):
    hook = _hook()
    r = hook.load_session_rules()
    return {"failed": r.failed, "rules": [hook.session_rule(p, r) or "none" for p in paths],
            "strip": [hook.strip_session_text(t, r) for t in texts],
            "problems": [bool(hook.session_rule_problem(x)) for x in lines]}


@pytest.mark.skipif(not PS, reason="Windows PowerShell only")
@pytest.mark.parametrize("setup", ["example", "none", "unreadable", "invalid"])
def test_powershell_and_python_agree(tmp_path, monkeypatch, transcripts, setup):
    home = tmp_path / "caphome"
    home.mkdir()
    f = home / "session-exclude-patterns.txt"
    if setup == "example":
        shutil.copy(RULES, f)
    elif setup == "unreadable":
        f.mkdir()
    elif setup == "invalid":
        f.write_text(RULES.read_text(encoding="utf-8") + "first:(a|aa)*\n", encoding="utf-8")
    monkeypatch.setenv("MERIDIAN_MEM_CAPTURE_HOME", str(home))
    paths = [p for p, _ in transcripts]
    texts = [t for t, _ in STRIP]
    lines = VALID + INVALID
    got = _ps_all(home, tmp_path, paths, texts, lines)
    want = _py_all(paths, texts, lines)
    assert got == want
    if setup == "example":
        assert want["rules"] == [n or "none" for _, n in transcripts]


def _home_with(tmp_path, text):
    home = tmp_path / "caphome"
    home.mkdir(exist_ok=True)
    (home / "session-exclude-patterns.txt").write_text(text, encoding="utf-8")
    return home


def test_rules_see_only_the_first_2000_characters(tmp_path, monkeypatch):
    """first:, agent: and keep-agent: match the first 2,000 characters of the text, in both languages."""
    home = _home_with(tmp_path, "first:needle\nagent:needle\n")
    monkeypatch.setenv("MERIDIAN_MEM_CAPTURE_HOME", str(home))
    paths = [str(_write_transcript(tmp_path / "near.jsonl", [_user("x" * 1990 + "needle")])),
             str(_write_transcript(tmp_path / "far.jsonl", [_user("x" * 2100 + "needle")])),
             str(_write_transcript(tmp_path / "agent-near.jsonl", [_agent("y" * 1990 + "needle")])),
             str(_write_transcript(tmp_path / "agent-far.jsonl", [_agent("y" * 2100 + "needle")]))]
    texts = ["x" * 1990 + "needle", "x" * 2100 + "needle"]
    want = {"failed": False, "rules": ["excluded", "none", "excluded", "none"], "strip": ["", "x" * 2100 + "needle"],
            "problems": []}
    assert _py_all(paths, texts, []) == want
    hook = _hook()
    assert hook.session_skipped("", "x" * 1990 + "needle") and not hook.session_skipped("", "x" * 2100 + "needle")
    if PS:
        assert _ps_all(home, tmp_path, paths, texts, []) == want


def test_recall_stays_fast_on_the_worst_rule_it_allows(tmp_path, monkeypatch):
    """One unbounded repeat, unanchored, against a 1 MB prompt and a 1 MB first turn."""
    import time
    home = _home_with(tmp_path, "first:.*x\nagent:.*x\nkeep-agent:a.*x\n")
    monkeypatch.setenv("MERIDIAN_MEM_CAPTURE_HOME", str(home))
    hook = _hook()
    t = _write_transcript(tmp_path / "big.jsonl", [_agent("a" * 100_000), _user("a" * 1_000_000)])
    start = time.perf_counter()
    assert not hook.session_skipped(str(t), "a" * 1_000_000)
    assert time.perf_counter() - start < 0.5


def test_recall_refuses_a_polynomial_rule_at_once(tmp_path):
    r"""\s*\s*\s*x took about 6 s on 500 spaces in Python; refused, recall injects nothing, fast."""
    import time
    v = _vault(tmp_path)
    home = _home_with(tmp_path, r"first:\s*\s*\s*x" + "\n")
    start = time.perf_counter()
    assert _recall(v, home, None, PROMPT + " " * 2000) == ""
    assert time.perf_counter() - start < 20  # a child Python start, not the match


# ---- recall -----------------------------------------------------------------------------------------------------

def _note(vault, rel, body):
    p = vault / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(f"---\ntype: concept\n---\n\n{body}\n", encoding="utf-8")


def _vault(tmp_path):
    v = tmp_path / "v"
    v.mkdir()
    _note(v, "Knowledge/Retention.md", "Set cleanupperioddays to 365 to keep old claude sessions.")
    return v


def _recall(vault, home, transcript=None, prompt=PROMPT):
    env = dict(os.environ, MERIDIAN_MEM_VAULT_PATH=str(vault), MERIDIAN_MEM_RECALL_ENABLED="1", MERIDIAN_MEM_CAPTURE_HOME=str(home))
    payload = {"prompt": prompt}
    if transcript:
        payload["transcript_path"] = str(transcript)
    p = subprocess.run([sys.executable, str(REPO / "hooks" / "obsidian-recall.py")], input=json.dumps(payload),
                       env=env, capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert p.returncode == 0, p.stderr
    return p.stdout.strip()


def test_recall_skips_an_excluded_session_and_a_matching_prompt(tmp_path, rules_home):
    v = _vault(tmp_path)
    t = _write_transcript(tmp_path / "w.jsonl", [_user(BRIEF)])
    assert _recall(v, rules_home, t) == ""
    assert _recall(v, rules_home, None, BRIEF + " " + PROMPT) == ""
    k = _write_transcript(tmp_path / "k.jsonl", [_agent(COORDINATOR), _user(PROMPT)])
    assert "Knowledge/Retention.md" in _recall(v, rules_home, k)


def test_recall_without_a_file_excludes_nothing(tmp_path):
    v = _vault(tmp_path)
    t = _write_transcript(tmp_path / "w.jsonl", [_user(BRIEF)])
    assert "Knowledge/Retention.md" in _recall(v, tmp_path / "no-home", t)
    assert "Knowledge/Retention.md" in _recall(v, tmp_path / "no-home", None, JOB + " " + PROMPT)


def test_recall_fails_closed_on_an_unusable_file(tmp_path):
    v = _vault(tmp_path)
    home = tmp_path / "caphome"
    (home / "session-exclude-patterns.txt").mkdir(parents=True)
    assert _recall(v, home) == ""
    bad = tmp_path / "bad"
    bad.mkdir()
    (bad / "session-exclude-patterns.txt").write_text("first:(a+)+$\n", encoding="utf-8")
    assert _recall(v, bad) == ""

