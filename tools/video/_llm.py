"""Shared LLM CLI helper for tools/video scripts.

    import _llm
    reply = _llm.ask("your prompt")   # str, ```json fences stripped; exits 1 on failure
    print(f"  LLM → {_llm.used()}")

Tries `claude -p` first; when Claude reports a session/rate/usage limit,
overload or quota, falls back to the Cursor agent CLI (`agent -p --trust`, or
`cursor agent -p --trust`). Any other Claude error is printed and exits 1.
"""
import re
import shutil
import subprocess
import sys

_LIMIT_RE = re.compile(r"session limit|rate limit|usage limit|overloaded|quota", re.I)
_used = "unknown"


def used():
    """Which CLI answered the last ask(): "claude", "cursor-agent" or "unknown"."""
    return _used


def strip_fences(s):
    """Strip ```json / ``` fences some models wrap output in, even when told not to."""
    s = s.strip()
    s = re.sub(r"^```[a-zA-Z]*\n?", "", s)
    s = re.sub(r"\n?```\s*$", "", s)
    return s.strip()


def _run(cmd):
    r = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True)
    return r.returncode, r.stdout, r.stderr


def ask(prompt):
    """Send one prompt, return the reply text. Exits 1 (SystemExit) if no CLI answers."""
    global _used
    try:
        code, out, err = _run(["claude", "-p", prompt])
    except FileNotFoundError:
        code, out, err = 127, "", "claude: command not found"
    if code == 0:
        _used = "claude"
        return strip_fences(out)

    claude_err = (out + err).strip()
    if not _LIMIT_RE.search(claude_err):
        print(claude_err, file=sys.stderr)
        sys.exit(1)

    print("  ⚠ Claude limit hit — falling back to Cursor agent", file=sys.stderr)
    if shutil.which("agent"):
        agent_cmd = ["agent"]
    elif shutil.which("cursor"):
        agent_cmd = ["cursor", "agent"]
    else:
        print(claude_err, file=sys.stderr)
        sys.exit("Error: Cursor agent CLI not found. Install via cursor.com/cli or run: agent login")

    code, out, err = _run([*agent_cmd, "-p", "--trust", prompt])
    if code == 0:
        _used = "cursor-agent"
        return strip_fences(out)
    print(claude_err, file=sys.stderr)
    print((out + err).strip(), file=sys.stderr)
    sys.exit(1)
