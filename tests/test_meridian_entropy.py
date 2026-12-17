"""A catch-all behind the deny-list, in capture and recall alike.

The deny-list (meridian_redact.RULES, brain-capture.ps1 $RedactRules) always trails new secret shapes. Behind it, a
token of 20+ characters with letters and digits and a high Shannon entropy is redacted when a secret-ish word ends
within 16 characters before it (key, token, secret, pass, pwd, auth, credential, bearer, sig, mdp, mot de passe); a
token of 32+ characters with upper case, lower case and digits and a very high entropy is redacted anywhere. Exempt:
40-hex git SHAs, UUIDs, sha512- integrity hashes, data: URI payloads, URL paths and slug or path shapes (every piece a
word, a word with a number, a number or a hex id).

The fixture cases (redact-shapes.json) run through both lists in test_meridian_redact_shapes.py; here: detection rates
on seeded random tokens, and both lists' output compared on a seeded mix of secrets and ordinary text.
"""
import json
import random
import shutil
import string
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "integrations" / "obsidian-mcp-server"))

ALPHABETS = {"base62": string.ascii_letters + string.digits,
             "base64": string.ascii_letters + string.digits + "+/",
             "hex": "0123456789abcdef"}
WORDS = ["api key", "token:", "secret =", "password is", "pwd", "auth", "credential", "Bearer", "sig=", "MDP :",
         "mot de passe :", "the key for prod is"]


def _token(rng, alphabet, n):
    return "".join(rng.choice(alphabet) for _ in range(n))


def _caught(text, secret):
    import meridian_redact
    return secret not in meridian_redact.redact(text)


@pytest.mark.parametrize("alphabet", ["base62", "base64", "hex"])
@pytest.mark.parametrize("n", [20, 24, 32])
def test_a_random_token_next_to_a_secret_word_is_redacted(alphabet, n):
    rng = random.Random(f"ctx-{alphabet}-{n}")
    hits = 0
    for _ in range(300):
        s = _token(rng, ALPHABETS[alphabet], n)
        hits += _caught(f"{rng.choice(WORDS)} {s} ok", s)
    assert hits >= 0.95 * 300, hits


@pytest.mark.parametrize("alphabet", ["base62", "base64"])
@pytest.mark.parametrize("n", [32, 40, 48, 64, 88])
def test_a_long_random_token_is_redacted_anywhere(alphabet, n):
    # Random base64 with a "/" used to pass as a path (2.6% at 40, 3.6% at 64, 7% at 88).
    # At 32 characters the entropy bar (4.2) and the digit requirement alone let about 1.5% of random tokens through.
    rng = random.Random(f"alone-{alphabet}-{n}")
    hits = 0
    for _ in range(1000):
        s = _token(rng, ALPHABETS[alphabet], n)
        hits += _caught(f"use {s} here", s)
    assert hits >= (0.97 if n == 32 else 0.99) * 1000, hits


@pytest.mark.parametrize("n", [40, 64, 88])
def test_a_random_base64_token_right_after_a_secret_word_is_never_taken_for_a_path(n):
    rng = random.Random(f"near-b64-{n}")
    hits = 0
    for _ in range(1000):
        s = _token(rng, ALPHABETS["base64"], n)
        hits += _caught(f"{rng.choice(['aws_secret', 'secret:', 'the token is', 'password ='])} {s}", s)
    assert hits >= 0.99 * 1000, hits


def test_the_aws_documentation_secret_is_redacted():
    assert _caught("aws_secret wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY", "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY")


def test_a_short_or_plain_token_with_no_secret_word_is_kept():
    import meridian_redact
    rng = random.Random("short")
    for _ in range(200):
        line = f"run {_token(rng, ALPHABETS['base62'], 24)} again"
        assert meridian_redact.redact(line) == line
    for line in ["build 9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08 ok",  # 64-hex hash, no word
                 "request a3bb189e8bf9388899912ace4e6543002f1d4a9b took 3 s",                   # 40-hex
                 "Episodes/2026-11-19-ffff0001.md and Logs/inbox/auto-2026-11-20-abcd1234.md",
                 # a path whose folders have random names (scratch and temp folders)
                 "see C:/Users/someone/AppData/Local/Temp/k9f3q2x8m1z7/s/b4c7d2e9f1a3k8m2/report.md",
                 # paths of the shapes sessions show (all-caps names, a hash and a UUID folder, a word like PASS
                 # before a drive path, a GitHub owner/repo slug)
                 "see C:/Users/someone/AppData/Local/Temp/toolrun/9c2e5a7d1b3f4e60/1f2e3d4c-5b6a-4789-8abc-def012345678/tasks/REVIEW_REPORT",
                 'grep -c "^PASS" C:/Users/someone/AppData/Local/Temp/toolrun/4d8e2a6c0b1f3e57/2a3b4c5d-6e7f-4a8b-9c0d-1e2f3a4b5c6d/log',
                 "clone github.com/someorg/Board-X12-Rev3-tools now"]:
        assert meridian_redact.redact(line) == line


def _mixed_lines():
    rng = random.Random("parity")
    lines = []
    for _ in range(160):
        a = ALPHABETS[rng.choice(list(ALPHABETS))]
        tok = _token(rng, a, rng.choice([16, 20, 24, 32, 40]))
        lines.append(rng.choice([f"{rng.choice(WORDS)} {tok}", f"plain {tok} text", f"x={tok}",
                                 f"path a/b/{tok}/c", f"https://host.example/{tok}", f"commit {tok} done"]))
    return lines


@pytest.mark.skipif(not shutil.which("powershell"), reason="Windows PowerShell only")
def test_powershell_and_python_redact_the_same_random_mix(tmp_path):
    import meridian_redact
    texts = _mixed_lines()
    src = tmp_path / "in.json"
    src.write_text(json.dumps(texts), encoding="utf-8")
    ps = (
        "$ErrorActionPreference='Stop'; "
        f"$env:USERPROFILE='{tmp_path}'; $env:MERIDIAN_MEM_CAPTURE_HOME='{tmp_path / 'home'}'; "
        f". '{REPO / 'windows' / 'capture' / 'brain-capture.ps1'}' -Lib; "
        f"$t = [IO.File]::ReadAllText('{src}', [Text.UTF8Encoding]::new($false)) | ConvertFrom-Json; "
        "$o = @($t | ForEach-Object { Protect-Text ([string]$_) }); "
        "[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false); "
        "ConvertTo-Json -InputObject $o -Compress"
    )
    p = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps],
                       capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout.strip().splitlines()[-1])
    want = [meridian_redact.redact(t) for t in texts]
    assert sum("[REDACTED]" in w for w in want) >= 40  # the mix exercises the catch-all
    assert got == want
