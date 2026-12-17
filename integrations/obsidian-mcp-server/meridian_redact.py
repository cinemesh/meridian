"""The capture's secret redaction (windows/capture/brain-capture.ps1, $RedactRules), for Python callers.

The recall hook runs every line it injects through redact(): episodes are redacted at capture, but a note
the user typed, or an episode written before a rule existed, can still hold a secret, and recall pastes
text into a prompt nobody asked for. tests/test_meridian_recall_facts.py checks these rules against the
PowerShell list, rule for rule, so the two cannot drift.

Order matters: private blocks first, then key=value pairs and URL credentials (value only), then bare
token shapes. Stdlib only.
"""

from __future__ import annotations

import math
import re
from typing import List, Tuple

RULES: List[Tuple[str, str]] = [
    (r"(?s)<private>.*?</private>", "[REDACTED]"),
    (r"(?s)-----BEGIN [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----(?:.*?-----END [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----|[A-Za-z0-9+/=\s]*)", "[REDACTED]"),
    (r"""(?i)\b([a-z0-9_]*?(?:api_?key|token|secret|password|passwd|passphrase|access_key|secret_key|_pass|_pwd))(\s*[:=\uff1a]\s*)("(?:[^"\\]|\\.)*"|'[^']*'|[^\s;,"']+)""", r"\1\2[REDACTED]"),
    (r'(?i)("[a-z0-9_\-]*(?:api_?key|apikey|token|secret|password|passwd|pwd|access_key|private_key)[a-z0-9_\-]*"\s*:\s*)"(?:[^"\\]|\\.)*"', r'\1"[REDACTED]"'),
    # Python-dict keys, docker's "auth", Basic auth, API Management keys, command lines, SAS sig=.
    (r"(?i)('[a-z0-9_\-]*(?:api_?key|apikey|token|secret|password|passwd|pwd|access_key|private_key)[a-z0-9_\-]*'\s*:\s*)'[^']*'", r"\1'[REDACTED]'"),
    (r'(?i)("auth"\s*:\s*)"[^"]*"', r'\1"[REDACTED]"'),
    (r"(?i)(\bauthorization\s*:\s*basic\s+)[A-Za-z0-9+/=]+", r"\1[REDACTED]"),
    (r"""(?i)(\b[a-z0-9\-]*subscription-?key\s*[:=]\s*)("[^"]*"|'[^']*'|[^\s;,"']+)""", r"\1[REDACTED]"),
    (r"""(\b(?:docker\s+login|sshpass)\b[^\r\n]*?\s-p\s*)("[^"]*"|'[^']*'|[^\s"']+)""", r"\1[REDACTED]"),
    (r"""(?i)(\bnet\s+use\b[^\r\n]*?/user:\S+\s+)("[^"]*"|'[^']*'|[^\s/"']\S*)""", r"\1[REDACTED]"),
    (r"(?i)(\blogin\s+\S+\s+password\s+)(\S+)", r"\1[REDACTED]"),
    (r"(?im)^(\s*password\s+)(\S+)(?=\s*$)", r"\1[REDACTED]"),
    (r"""(?i)(\bConvertTo-SecureString(?:\s+-(?:String|AsPlainText|Force)\b)*\s+)("[^"]*"|'[^']*'|[^\s"'\-]\S*)""", r"\1[REDACTED]"),
    (r"""(?i)([?&]sig=)[^&\s"']+""", r"\1[REDACTED]"),
    (r"""(?i)(--(?:password|passwd|pass|token|auth-token|api-?key|secret|client-secret)(?:=|\s+))("[^"]*"|'[^']*'|[^\s"']+)""", r"\1[REDACTED]"),
    # PowerShell -Password, JSON "pass", PHP =>, .NET <add key value>, XML <password>,
    # Authorization: token, query ?pass=, a token as URL user, az login -p, redis-cli -a, French mot de passe /
    # MDP, Telegram bot, SendGrid and PuTTY keys.
    (r"""(?i)(\s-(?:Password|Passwd|PlainTextPassword|Token|AccessToken|ApiKey|Secret|ClientSecret)\s+)("[^"]*"|'[^']*'|[^\s"'$(\-]\S*)""", r"\1[REDACTED]"),
    (r'(?i)("(?:pass|pw|mdp)"\s*:\s*)"(?:[^"\\]|\\.)*"', r'\1"[REDACTED]"'),
    (r"""(?i)((["'])(?:[a-z0-9_\-]*(?:api_?key|apikey|token|secret|password|passwd|pwd|access_key|private_key)[a-z0-9_\-]*|pass|pw)\2\s*=>\s*)("(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')""", r"\1[REDACTED]"),
    (r'(?i)(<add\s+key\s*=\s*"[^"]*(?:api_?key|apikey|token|secret|password|passwd|pwd|access_key|private_key)[^"]*"\s+value\s*=\s*")[^"]*', r"\1[REDACTED]"),
    (r"(?i)(<(password|passwd|pwd|secret|token|api_?key|apikey|passphrase|private_?key|client_?secret|access_?token)>)[^<]+(</\2>)", r"\1[REDACTED]\3"),
    (r"""(?i)(\bauthorization\s*:\s*(?:token|apikey|api-key|key|sso-key|sharedkey)\s+)[^\s"']+""", r"\1[REDACTED]"),
    (r"""(?i)([?&](?:pass|password|passwd|pwd|pw|token|access_token|refresh_token|api_?key|apikey|secret|client_secret|key)=)[^&\s"'#]+""", r"\1[REDACTED]"),
    (r"(?i)\b(https?://)[A-Za-z0-9_\-]{20,}@", r"\1[REDACTED]@"),
    (r"""(\b(?:az\s+login\b[^\r\n]*?\s-p|redis-cli\b[^\r\n]*?\s-a)\s+)("[^"]*"|'[^']*'|[^\s"']+)""", r"\1[REDACTED]"),
    (r"""(?i)\b([a-z0-9_]*?mdp|mot\s+de\s+passe)(\s*[:=\uff1a]\s*)("(?:[^"\\]|\\.)*"|'[^']*'|[^\s;,"']+)""", r"\1\2[REDACTED]"),
    (r"\b\d{8,10}:[A-Za-z0-9_\-]{35}\b", r"[REDACTED]"),
    (r"\bSG\.[A-Za-z0-9_\-]{16,}\.[A-Za-z0-9_\-]{16,}", r"[REDACTED]"),
    (r"(Private-Lines:\s*\d+)(?:\r?\n[A-Za-z0-9+/=]+(?![^\r\n]))+", r"\1 [REDACTED]"),
    (r"(\bcurl\b[^\r\n]*?\s(?:-u|--user)\s+)([^\s:]+):(\S+)", r"\1\2:[REDACTED]"),
    (r"(?i)\b((?:AccountKey|SharedAccessKey)=)[^;\s]+", r"\1[REDACTED]"),
    (r"(?i)(https://hooks\.slack\.com/services/)[A-Za-z0-9/_\-]+", r"\1[REDACTED]"),
    (r"(?i)(https://(?:ptb\.|canary\.)?discord(?:app)?\.com/api/webhooks/)[A-Za-z0-9/_\-]+", r"\1[REDACTED]"),
    (r"(\bmysql(?:dump|admin)?\b[^\r\n]*?\s-p)([^\s-][^\s]*)", r"\1[REDACTED]"),
    (r"""(?i)\b(password|passwd|pwd|secret|token|api[_-]?key)(\s*[:=\uff1a]\s*)("(?:[^"\\]|\\.)*"|'[^']*'|[^\s;,"']+)""", r"\1\2[REDACTED]"),
    (r"\bAIza[0-9A-Za-z_\-]{30,}", "[REDACTED]"),
    (r"\b[sr]k_(?:live|test)_[A-Za-z0-9]{10,}", "[REDACTED]"),
    (r"\bglpat-[A-Za-z0-9_\-]{20,}", "[REDACTED]"),
    (r"\bhf_[A-Za-z0-9]{30,}", "[REDACTED]"),
    (r"\bnpm_[A-Za-z0-9]{30,}", "[REDACTED]"),
    (r"\bgithub_pat_[A-Za-z0-9_]{20,}", "[REDACTED]"),
    (r"\b(?:whsec_[A-Za-z0-9+/=]{16,}|GOCSPX-[A-Za-z0-9_\-]{16,}|ya29\.[A-Za-z0-9_\-]{16,}|xapp-[A-Za-z0-9\-]{16,}|glsa_[A-Za-z0-9_]{20,})", "[REDACTED]"),
    (r"(?i)\b([a-z][a-z0-9+.\-]*://)[^\s:/@]+:[^\s@/]+@", r"\1[REDACTED]@"),
    (r"sk-ant-[A-Za-z0-9_\-]{10,}", "[REDACTED]"),
    (r"\bsk-[A-Za-z0-9_\-]{16,}", "[REDACTED]"),
    (r"\bgh[pousr]_[A-Za-z0-9]{20,}", "[REDACTED]"),
    (r"\bxox[abposr]-[A-Za-z0-9\-]{10,}", "[REDACTED]"),
    (r"\bAKIA[0-9A-Z]{16}\b", "[REDACTED]"),
    (r"\beyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}", "[REDACTED]"),
    (r"(?i)\bbearer\s+[A-Za-z0-9._~+/\-]{8,}=*", "Bearer [REDACTED]"),
]

_COMPILED = [(re.compile(p), r) for p, r in RULES]

# A catch-all behind the deny-list, which always trails new shapes. A token of 20+
# characters with letters and digits and entropy >= ENTROPY_NEAR is redacted when a secret-ish word ends within
# 16 characters before it on its line; one of 32+ characters with upper case, lower case and digits and entropy >=
# ENTROPY_ALONE is redacted anywhere outside a URL. Exempt: 40-hex git SHAs, UUIDs, sha512- integrity hashes, data:
# URI payloads, and slug or path shapes (every piece a word, a word with a number, a number, or a hex id). Measured on
# 240,486 lines of code, docs, lockfiles, CI and git logs: no false positive. The same code is Protect-Entropy in
# brain-capture.ps1; tests/test_meridian_entropy.py compares both outputs.
_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9+/_\-])[A-Za-z0-9+/_\-]{20,}={0,2}(?![A-Za-z0-9+/_\-=])")
_SECRET_WORD_RE = re.compile(
    r"(?i)(?:key|keys|token|tokens|secret|secrets|pass|password|passwd|passphrase|pwd|auth|authorization|credential"
    r"|credentials|bearer|sig|signature|mdp|mot\s+de\s+passe)(?![A-Za-z])(?=.{0,16}$)")
_EXEMPT_RE = re.compile(r"^(?:[0-9a-fA-F]{40}|[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
                        r"|[Ss][Hh][Aa][0-9]+-.*)$")
_PIECE_RE = re.compile(r"^(?:[A-Za-z]+|[A-Za-z]{0,12}[0-9]{1,6}|[0-9]+[A-Za-z]{0,3}|.{1,3})$")
_HEX_PIECE_RE = re.compile(r"^[0-9a-f]{7,64}$")
_WORD_PIECE_RE = re.compile(r"^[A-Za-z]{3,}$")
_DRIVE_BEFORE_RE = re.compile(r"(?:^|[^A-Za-z0-9])[A-Za-z]:$")
# A path piece that reads as words: lower case, Capitalised or CamelCase with every hump 3+ letters, or 3+ capitals
# (AppData, WindowsTerminal, README; not bPxRfi or kQzm, which random base64 yields).
_WORDY_RE = re.compile(r"^(?:(?:[A-Z][a-z]{2,}|[a-z]{3,})+|[A-Z]{3,})$")
ENTROPY_NEAR = 3.0
ENTROPY_ALONE = 4.2


def _entropy(s: str) -> float:
    counts = [0] * 128
    for ch in s:
        counts[ord(ch)] += 1
    n = len(s)
    e = 0.0
    for c in counts:
        if c:
            p = c / n
            e -= p * math.log(p, 2)
    return e


def _is_slug(core: str, near_word: bool = False) -> bool:
    pieces = [p for p in re.split(r"[-_/+=]+", core) if p]
    # A path, random folder names and all: 2+ pieces of only letters, every one of them word-like, and no "+" (base64).
    # Never a path right after a secret word (near_word): the AWS example secret and 3-7% of random base64 look like one.
    if not near_word and "/" in core and "+" not in core:
        letters = [p for p in pieces if _WORD_PIECE_RE.match(p)]
        if len(letters) >= 2 and all(_WORDY_RE.match(p) for p in letters):
            return True
    return all(_PIECE_RE.match(p) or (len(pieces) > 1 and _HEX_PIECE_RE.match(p)) for p in pieces)


def _entropy_sub(m: "re.Match") -> str:
    tok = m.group(0)
    core = tok.rstrip("=")
    text = m.string
    line_start = text.rfind("\n", 0, m.start()) + 1
    before = text[line_start:m.start()]
    near_word = _SECRET_WORD_RE.search(before[-64:]) is not None
    if near_word and core.startswith("/") and _DRIVE_BEFORE_RE.search(before):
        near_word = False  # "C:" then a path: a Windows path whose own words ("PASS" in a log name) are not a secret's label
    if _EXEMPT_RE.match(core) or _is_slug(core, near_word) or before.endswith("base64,"):
        return tok
    upper = any("A" <= ch <= "Z" for ch in core)
    lower = any("a" <= ch <= "z" for ch in core)
    digit = any("0" <= ch <= "9" for ch in core)
    e = _entropy(core)
    if len(core) >= 20 and (upper or lower) and digit and e >= ENTROPY_NEAR and near_word:
        return "[REDACTED]"
    if len(core) >= 32 and upper and lower and digit and e >= ENTROPY_ALONE and not re.search(r"://\S*$", before):
        return "[REDACTED]"
    return tok


def redact_entropy(text: str) -> str:
    return _TOKEN_RE.sub(_entropy_sub, text)


def redact(text: str) -> str:
    for rx, rep in _COMPILED:
        text = rx.sub(rep, text)
    return redact_entropy(text)
