"""The invented vaults and the fixed query set of tests/test_rank_parity.py, and the runner that measures an
engine on them. tests/fixtures/rank_parity/record.py records the frozen outputs with the same runner.

Everything here is made up: no note, name or path comes from a real vault. The silence prompts are the 31
generic coding prompts of the personal eval's built-in silence set.

Run as a script, this file is the child process both sides use:
    python tests/_rank_parity.py <job.json>
The job names the engine (a plugin root), the queries and prompts, and an output file. The child's settings,
the vault and the index among them, come from its environment, set by the parent (child_env).
"""

from __future__ import annotations

import io
import json
import os
import sys
from contextlib import redirect_stdout
from datetime import datetime, timedelta
from pathlib import Path

# Every age in the vaults and every age the engine computes is taken against this moment.
FROZEN_NOW = datetime(2026, 6, 15, 12, 0, 0)
LIMITS = (6, 10)  # 6: the recall call (MAX_NOTES + 4); 10: the personal eval's CLI call
# The setting families a child must not inherit: Meridian's own names and the older names it still reads.
FAMILIES = ("OBSIDIAN_", "CEREBRO_", "BRAIN_", "MERIDIAN_MEM_")


def _fm(**fields) -> str:
    return "---\n" + "".join(f"{k}: {v}\n" for k, v in fields.items()) + "---\n\n"


def _crlf(text: str) -> str:
    """`text` with Windows line endings, as a note saved by a Windows editor."""
    return text.replace("\n", "\r\n")


def _long(topic: str, n: int) -> str:
    """A long body that mentions `topic` in some paragraphs only, so it is cut into several chunks."""
    out = []
    for k in range(n):
        if k % 4 == 1:
            out.append(f"Paragraph {k}: the {topic} came up again; the review kept the earlier wording.")
        else:
            out.append(f"Paragraph {k}: filler about scheduling, room bookings and the shared calendar, "
                       f"with nothing else of note in it, written so the note runs long enough to chunk.")
    return "\n\n".join(out) + "\n"


# (path, text, age in days of the file's modified time)
MAIN = [
    # ---- projects
    ("Projects/Staging gateway.md", _fm(type="project", date="2026-05-30", status="active") +
     "## For future agent\n\nThe staging gateway listens on port 9443 since the May cutover.\n\n"
     "The gateway sits in front of the checkout service and the users endpoint.\n", 16),
    ("Projects/Staging gateway 2024.md", _fm(type="project", date="2024-03-02", status="superseded",
                                             superseded_by='"[[Staging gateway]]"') +
     "The staging gateway port was 8443. Staging gateway port 8443 stays open for the old clients. "
     "Gateway gateway port.\n", 700),
    ("Projects/Dock rebuild.md", _fm(type="project", date="2026-04-10") +
     "Dock rebuild project. The harbour permit is needed before work starts. Backlog: pilings, "
     "lighting, the crane rental.\n", 60),
    ("Projects/Billing retry policy.md", _fm(type="project", date="2026-02-01") +
     "Billing retry policy: three retries, exponential backoff, the last decision moved the window to 48 hours.\n"
     "The payments vendor rotates api keys every 90 days.\n", 130),
    ("Projects/Solar install.md", _fm(type="project", updated="2026-06-01", date="2025-09-12") +
     "Solar install budget: the actual budget is 4,200 after the inverter swap.\n", 14),
    ("Projects/Ingest worker.md", _fm(type="project", date="2026-03-03") +
     "The ingest worker writes structured logs; logging is pino with one line per job.\n"
     "Running jobs log their start and end. It runs on the shared queue.\n", 100),
    ("Projects/Checkout service.md", _fm(type="project", date="2026-01-20") +
     "Checkout service: the failing test was a timezone bug in parse_date. "
     "Pagination for the users endpoint landed in January.\n", 150),
    ("Projects/Release train.md", _fm(type="project", date="2026-05-05") +
     "Release train: to-do list before each release lives in Tasks. The CI pipeline runs the linter "
     "and the db migration check.\n", 40),
    # ---- knowledge
    ("Knowledge/Kestrel valve.md", _fm(type="concept") +
     "The kestrel valve torque is forty newton metres, checked every spring. Maintenance owner: Ana Lopes.\n", 220),
    ("Knowledge/Ana Lopes.md", _fm(type="person", date="2025-11-02") +
     "Ana Lopes runs maintenance. Met Ana about the kestrel valve and the dock rebuild.\n", 225),
    ("Knowledge/Harrowgate Supply.md", _fm(type="company") +
     "Harrowgate Supply: contract renewal each March; the supplier report lists the po number per order.\n", 300),
    ("Knowledge/Harrowgate Supply people.md", _fm(type="organization") +
     "Contacts at Harrowgate Supply for the contract renewal and the supplier report.\n", 301),
    ("Knowledge/Quay office.md", _fm(type="place") +
     "The quay office issues the harbour permit and keeps the dock keys.\n", 302),
    ("Knowledge/Deploy script.md", _fm(type="tool", date="2023-08-01", status="archived") +
     "The old deploy script pushed by rsync. We still use the deploy script for the docs site.\n", 900),
    ("Knowledge/Deploy pipeline.md", _fm(type="concept", date="2026-04-20") +
     "The deploy pipeline replaced the deploy script for every service but the docs site.\n", 55),
    ("Knowledge/Gateway plan v1.md", _fm(type="concept", status="superseded") +
     "Gateway rollout plan: blue green, gateway first. Gateway rollout plan: blue green. Gateway rollout plan.\n",
     400),
    ("Knowledge/Gateway plan v2.md", _fm(type="concept") + "Gateway rollout plan: canary in two waves.\n", 350),
    ("Knowledge/Pricing 2025.md", _fm(type="concept") +
     "Widget pricing table, pricing table, pricing for the widget line in 2025.\n", 380),
    ("Knowledge/Pricing 2026.md", _fm(type="concept", supersedes='"[[Pricing 2025]]"') +
     "Widget pricing table for the widget line.\n", 90),
    ("Knowledge/Onboarding checklist.md", _fm(type="concept", status="Superseded") +
     "Onboarding checklist: laptop, badge, accounts. Replaced in spring.\n", 500),
    ("Knowledge/Onboarding guide.md", "---\ntype: concept\nrelations:\n  supersedes:\n"
     "    - \"[[Onboarding checklist]]\"\n---\n\nOnboarding guide: laptop, badge, accounts, a buddy.\n", 80),
    ("Knowledge/Retention policy.md", _fm(type="concept", date="2026-06-10", status="on-hold") +
     "Retention policy: keep transcripts 365 days; recently changed from 180.\n", 5),
    ("Knowledge/Retention policy draft.md", _fm(type="concept", date="2025-01-10", status="deprecated") +
     "Retention policy draft: keep transcripts 180 days. Retention retention.\n", 520),
    ("Knowledge/Cache layer.md", "---\nType: concept\nStatus: archived\n---\n\n"
     "Cache layer: a read-write lock guards the cache; a mutex guarded it before. Read-write locks scale.\n",
     260),
    ("Knowledge/Async notes.md", _fm(type="concept") +
     "Async/await reads like promises with less nesting. Promises chain then().\n", 410),
    ("Knowledge/Email validation.md", _fm(type="concept") +
     "Validate an email address with a library, not a regex; the address field accepts plus tags.\n", 420),
    ("Knowledge/Docker layers.md", _fm(type="concept") +
     "The docker build cache breaks when package.json changes before npm install; copy it first.\n", 430),
    ("Knowledge/Python notes.md", _fm(type="concept") +
     "List comprehension returns a list; print returns None, so [print(x) for x in xs] is a list of None.\n", 440),
    ("Knowledge/Knowledge management.md", _fm(type="concept") +
     "\u77e5\u8b58\u7ba1\u7406\u30b7\u30b9\u30c6\u30e0\u306e\u8a2d\u8a08 and the reading list.\n", 450),
    ("Knowledge/Long meeting notes.md", _fm(type="concept", date="2026-03-15") +
     _long("billing retry policy", 18), 95),
    ("Knowledge/Status board.md", "type: log\n\nNo frontmatter here. Status board for the dock rebuild and the gateway.\n",
     33),
    ("Knowledge/Empty front.md", "---\n---\nA note with an empty frontmatter block about the gateway.\n", 34),
    ("Knowledge/Plain words.md", "Plain note, no frontmatter: the harbour permit, the quay office, the dock.\n", 35),
    ("Knowledge/Blank.md", "", 36),
    ("Knowledge/Only spaces.md", "   \n", 37),
    ("Knowledge/Identifiers.md", _fm(type="concept") +
     "Helpers: parse_date, po_number, ci_runner. The parse_date helper needs a unit test.\n", 120),
    ("Knowledge/Reporting.md", _fm(type="concept") +
     "Reports and reporting: the weekly report, the reporting job, report templates.\n", 121),
    # ---- journal, logs and dailies
    ("Journal/2026-06-08.md", "# 2026-06-08\n\nDaily standup: the gateway port moved; billing retry policy discussed.\n", 7),
    ("Journal/2026-06-09.md", _fm(date="2026-06-09") + "Standup notes: deploy pipeline green, harbour permit pending.\n", 6),
    ("Journal/Week 23.md", _fm(type="concept", date="2026-06-05") + "Week 23 standup notes: the release train slipped.\n", 10),
    ("Logs/2026-05-20.md", _fm(type="log") + "Log: rotated the api keys for the payments vendor.\n", 26),
    ("Daily/2026-06-11.md", "Daily: standup notes, gateway port check, onboarding guide review.\n", 4),
    ("Ops/dev logs/build.md", "Build log: the docker build cache missed on npm install twice.\n", 12),
    ("Notes/Worklog.md", _fm(type="worklog") + "Worklog: billing retry policy tests, checkout service pagination.\n", 15),
    ("Notes/Dev log.md", _fm(type="dev-log") + "Dev log: logging changes in the ingest worker.\n", 17),
    ("Notes/Daily typed.md", _fm(type="daily") + "Daily note: standup notes and the gateway.\n", 18),
    # ---- tasks
    ("Tasks/Agent/Renew the harbour permit.md", _fm(type="task", status="open") + "Renew the harbour permit.\n", 20),
    ("Tasks/Agent/Book the crane for the dock rebuild.md", _fm(type="task", status="open") +
     "Book the crane for the dock rebuild before the harbour permit lapses.\n", 21),
    ("Tasks/Human/Rotate the payments api keys.md", _fm(type="task", status="open") +
     "Rotate the api keys for the payments vendor.\n", 22),
    ("Tasks/Human/Write the parse_date unit test.md", _fm(type="task", status="done") +
     "Write a unit test for the parse_date helper.\n", 23),
    ("Tasks/Agent/Gateway port check.md", _fm(type="task") + "Check the staging gateway port after the cutover.\n", 24),
    # ---- sources, raw material, the log
    ("Sources/inbox/2026-06-12 - gateway thread.md", _fm(type="source", date="2026-06-12") +
     "Thread: is the staging gateway still on 8443? No, 9443 now.\n", 3),
    ("raw/gateway export.md", "Raw export: staging gateway port 9443, staging gateway port 8443, gateway gateway.\n", 2),
    ("log.md", "## [2026-06-12] save | Projects/Staging gateway.md\n## [2026-06-11] save | gateway port\n", 1),
    # ---- episodes
    ("Sources/Episodes/2026-05-02-ab12cd34.md", _fm(type="episode", session="ab12cd34", date="2026-05-02") +
     "user: the checkout service test is flaky again\n\nassistant: the flaky test failed on parse_date with a "
     "timezone; fixed by pinning UTC.\n\nuser: and the docker build?\n\nassistant: the npm install layer "
     "is cached again.\n", 44),
    ("Sources/Episodes/2026-06-01-ef56ab78.md", _fm(type="episode", session="ef56ab78", date="2026-06-01") +
     "user: what port is the staging gateway on now\n\nassistant: 9443 since the cutover; 8443 is closed.\n", 14),
    ("Sources/Episodes/2026-04-11-cd34ef56.md", _fm(type="episode", session="cd34ef56", date="2026-04-11") +
     _long("billing retry policy decision", 12), 65),
    # ---- Windows line endings: CRLF, a BOM before CRLF, a lone CR, and two twins that differ only in their
    # line endings (equal scores, so the newer, CRLF one comes first)
    ("Knowledge/Ferry timetable.md", _crlf(_fm(type="concept", date="2026-05-25") +
     "Ferry timetable: the harbour ferry leaves the quay at 07:40 and 17:10.\n"
     "Winter sailings drop to one a day.\n"), 28),
    ("Projects/Ferry contract.md", "\ufeff" + _crlf(_fm(type="project", date="2026-05-18", status="active") +
     "## For future agent\n\nFerry contract with the quay office: renewal due in August.\n"
     "The harbour ferry timetable is annexed.\n"), 27),
    ("Knowledge/Mooring fees.md", "Mooring fees list.\rMooring fees rose in spring.\rThe quay office bills them.\r", 32),
    ("Knowledge/Tide table A.md", _crlf(_fm(type="concept", date="2026-04-01") +
     "Tide table for the outer harbour.\nSpring tides peak near the quay steps.\n"
     "Check the tide table before launching.\n"), 29),
    ("Knowledge/Tide table B.md", _fm(type="concept", date="2026-04-01") +
     "Tide table for the outer harbour.\nSpring tides peak near the quay steps.\n"
     "Check the tide table before launching.\n", 31),
]

SMALL = [
    ("Projects/South roof.md", _fm(type="project", date="2026-05-01") +
     "Twelve panels for the south roof, two quotes in hand. The solar inverter is on order.\n", 40),
    ("Knowledge/Inverter.md", _fm(type="tool") + "The inverter model takes a firmware update every quarter.\n", 41),
    ("Knowledge/Garden.md", _fm(type="concept") + "Raised beds, tomatoes and the rain barrel.\n", 42),
    ("Knowledge/Regex cheatsheet.md", _fm(type="concept") + "A regex for dates: \\d{4}-\\d{2}-\\d{2}.\n", 43),
    ("Knowledge/Git tips.md", _fm(type="concept") + "Undo the last commit and keep changes: git reset --soft HEAD~1.\n", 44),
    ("Journal/2026-06-01.md", "Standup: panels arrive Friday.\n", 14),
    ("Tasks/Agent/Order the inverter.md", _fm(type="task") + "Order the inverter for the solar panels.\n", 15),
    ("Knowledge/Bikes.md", _fm(type="concept", status="archived") + "Old bike notes, the tubeless setup.\n", 400),
]

# The crowded vault (notes first): the main vault after a backfill of 40 sessions. Each topic below comes back
# in four sessions that use the words of a query or a silence prompt more often than the notes do, so Episodes
# outrank curated notes and make those words common across the index, as a history import does.
TALK = [
    ("is the staging gateway port still the old one", "the staging gateway answered on its port, nothing changed"),
    ("the billing retry policy fired again", "billing retry policy retries ran, the retry window held"),
    ("the failing test in the checkout service is back", "the checkout service test failed, then passed on rerun"),
    ("my docker build invalidates the npm install layer", "the docker build cache missed the npm install layer"),
    ("how do I undo my last commit and keep the changes", "undo the commit with a soft reset, the changes stay"),
    ("a regex that matches ISO 8601 dates", "the regex for ISO 8601 dates needs anchors"),
    ("mutex or read-write lock for the cache layer", "a read-write lock lets readers share, a mutex does not"),
    ("the harbour permit for the dock rebuild", "the harbour permit is still pending for the dock rebuild"),
    ("the CI pipeline failed on the db migration", "the db migration check in the CI pipeline timed out"),
    ("why does my list comprehension return None", "print returns None, so the list comprehension holds None"),
]


def _backfill() -> list:
    out = []
    for k in range(40):
        ask, answer = TALK[k % len(TALK)]
        age = 3 + (k * 7) % 90
        day = (FROZEN_NOW - timedelta(days=age)).date().isoformat()
        sid = f"{0xC0DE0000 + k:08x}"
        out.append((f"Sources/Episodes/{day}-{sid}.md", _fm(type="episode", session=sid, date=day) +
                    f"user: {ask}, round {k}?\n\nassistant: {answer} in round {k}.\n\n"
                    f"user: and {ask.split(' ', 2)[-1]}?\n\nassistant: same as before, {answer}.\n", age))
    return out


VAULTS = {"main": MAIN, "small": SMALL, "crowded": MAIN + _backfill()}

QUERIES = [
    "what port does the staging gateway listen on",
    "what is the current staging gateway port",
    "latest decision on the billing retry policy",
    "who owns the kestrel valve maintenance",
    "how do we rotate the api keys for the payments vendor",
    "renew the harbour permit",
    "tasks for the harbour permit",
    "what is in the backlog for the dock rebuild",
    "to-do list for the release train",
    "todo: book the crane",
    "logging setup for the ingest worker",
    "parse_date helper behaviour",
    "po number on the supplier report",
    "report reporting reports",
    "\u77e5\u8b58\u7ba1\u7406",
    "CI pipeline failing on the db migration",
    "read-write lock in the cache layer",
    "what did we decide with Ana Lopes",
    "Harrowgate Supply contract renewal",
    "daily standup notes",
    "gateway rollout plan blue green",
    "widget pricing table",
    "onboarding checklist laptop badge",
    "do we still use the old deploy script",
    "actual budget for the solar install",
    "recently changed retention policy",
    "the flaky test in the checkout service episode",
    "the",
    "go do it",
    "quay office keys",
    "status board",
    "empty frontmatter gateway",
    "whitespace only",
    "Paragraph filler scheduling",
    "gateway",
    "ingest_worker logs running",
    "what changed in week 23",
    "how far along is the solar install",
    "inverter firmware",
    "harbour ferry timetable",
    "ferry contract renewal",
    "mooring fees",
    "check the tide table before launching",
]

SILENCE = [
    "ok", "yes", "thanks", "go ahead", "looks good, continue", "do it", "next one please", "hmm",
    "why is my python list comprehension returning None?",
    "how do I center a div with flexbox?",
    "explain the difference between a mutex and a semaphore",
    "write a regex that matches ISO 8601 dates",
    "what does git rebase --onto do?",
    "fix the failing test in the checkout service",
    "convert this SQL query to use a CTE instead of a subquery",
    "how do I debounce a React useEffect callback?",
    "what is the time complexity of quicksort in the worst case?",
    "add pagination to the users endpoint",
    "rename this function across the project and update the imports",
    "why does my docker build keep invalidating the npm install layer?",
    "show me how to write a bash loop over files with spaces in the names",
    "what is the difference between TCP and UDP?",
    "refactor this class to use dependency injection",
    "my CSS grid has an unexpected gap on mobile, any idea?",
    "summarize the changes in the last three commits",
    "what is the difference between a mutex lock and a read-write lock in Rust?",
    "what is a good name for a function that validates an email address?",
    "can you explain how async/await differs from promises in JavaScript?",
    "run the linter and fix whatever it complains about",
    "write a unit test for the parse_date helper",
    "how do I undo my last commit but keep the changes?",
]


def build(root: Path, name: str) -> Path:
    """Write vault `name` under `root` (line endings as given, fixed modified times) and return its folder."""
    vault = root / name
    for k, (rel, text, age) in enumerate(VAULTS[name]):
        path = vault / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8", newline="") as out:
            out.write(text)
        # Distinct times, a minute apart at most, so "newest first" never ties.
        stamp = (FROZEN_NOW - timedelta(days=age, minutes=k)).timestamp()
        os.utime(path, (stamp, stamp))
    return vault


def child_env(base: dict, settings: dict) -> dict:
    """`base` without any setting of the four families, plus `settings`."""
    env = {k: v for k, v in base.items() if not k.upper().startswith(FAMILIES)}
    return {**env, **settings}


# ---- the child --------------------------------------------------------------------------------------

def _engine(root: Path):
    sys.path.insert(0, str(root / "scripts"))
    sys.path.insert(0, str(root / "integrations" / "obsidian-mcp-server"))
    import vault_ops

    vault_ops._now = lambda: FROZEN_NOW
    return vault_ops


_HIT_KEYS = ("path", "title", "kind", "date", "session", "cites", "snippet", "passage")
_STAT_KEYS = ("N", "idf", "matched", "pre_partition_ranking", "pre_partition_top")


def _search(vault_ops, query: str) -> dict:
    out = {}
    for limit in LIMITS:
        stats: dict = {}
        hits = vault_ops.search(query, limit=limit, semantic=False, stats=stats, episodes=True)
        if limit == LIMITS[0]:
            out[str(limit)] = {"hits": [{k: h[k] for k in _HIT_KEYS if k in h} for h in hits],
                               "stats": {k: stats[k] for k in _STAT_KEYS if k in stats}}
        else:
            out[str(limit)] = {"hits": [h["path"] for h in hits]}
    return out


def _hook_runs(root: Path, prompts: list) -> dict:
    """What the recall hook does with each prompt, all in this process: the context it injects (or "")
    and its log row without the time stamp. Its deadline timer is not armed (a batch outlives it)."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("recall_hook", root / "hooks" / "obsidian-recall.py")
    hook = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(hook)
    hook._arm_deadline = lambda *a, **k: None
    vault = Path(os.environ["MERIDIAN_MEM_VAULT_PATH"])
    out = {}
    for prompt in prompts:
        logs = vault / ".claude-runs"
        for f in logs.glob("recall-*.jsonl") if logs.is_dir() else []:
            f.unlink()
        sys.stdin = io.StringIO(json.dumps({"prompt": prompt}))
        printed = io.StringIO()
        with redirect_stdout(printed):
            hook.main()
        text = printed.getvalue().strip()
        context = json.loads(text)["hookSpecificOutput"]["additionalContext"] if text else ""
        rows = [json.loads(line) for f in sorted(logs.glob("recall-*.jsonl")) if logs.is_dir()
                for line in f.read_text(encoding="utf-8").splitlines() if line.strip()]
        row = {k: v for k, v in (rows[-1] if rows else {}).items() if k != "ts"}
        out[prompt] = {"context": context, "log": row}
    return out


def child(job_file: str) -> None:
    job = json.loads(Path(job_file).read_text(encoding="utf-8"))
    root = Path(job["engine"])
    vault_ops = _engine(root)
    result = {"search": {q: _search(vault_ops, q) for q in job["queries"]}}
    result["hook"] = _hook_runs(root, job["prompts"])
    Path(job["out"]).write_text(json.dumps(result, ensure_ascii=True, indent=1, sort_keys=True), encoding="utf-8")


def measure(engine: Path, vault: Path, index_on: bool, work: Path) -> dict:
    """Run the child on `engine` against `vault` (index on or off) and return what it measured."""
    import subprocess

    work.mkdir(parents=True, exist_ok=True)
    tag = "index" if index_on else "scan"
    job = {"engine": str(engine), "queries": QUERIES + SILENCE, "prompts": QUERIES + SILENCE,
           "out": str(work / f"{vault.name}-{tag}.json")}
    job_file = work / f"{vault.name}-{tag}.job.json"
    job_file.write_text(json.dumps(job), encoding="utf-8")
    env = child_env(os.environ, {
        "MERIDIAN_MEM_VAULT_PATH": str(vault),
        "MERIDIAN_MEM_INDEX": "1" if index_on else "0",
        "MERIDIAN_MEM_INDEX_DIR": str(work / f"index-{vault.name}-{tag}"),
        "MERIDIAN_MEM_SEARCH_WHOLEWORD": "1",  # as the live hook runs
        "MERIDIAN_MEM_RECALL_ENABLED": "1",
        "MERIDIAN_MEM_ENV_FILE": str(work / "no-such-folder" / ".env"),
        "MERIDIAN_MEM_CAPTURE_HOME": str(work / "capture-home"),
    })
    env["PYTHONIOENCODING"] = "utf-8"
    done = subprocess.run([sys.executable, str(Path(__file__).resolve()), str(job_file)], env=env,
                          capture_output=True, text=True, encoding="utf-8", timeout=1800)
    if done.returncode != 0:
        raise RuntimeError(f"child failed ({done.returncode}):\n{done.stderr[-4000:]}")
    return json.loads(Path(job["out"]).read_text(encoding="utf-8"))


if __name__ == "__main__":
    child(sys.argv[1])
