"""One function, three free backends: ask(prompt, backend) -> dict.

gemini : free API key. Used for the PLAYER (plain model call, no tools, no file access).
claude : Claude Code CLI signed in with your plan. Default for the CREATOR.
codex  : Codex CLI signed in with ChatGPT. Backup for the CREATOR.

  python -m crossword.llm            # test every backend you have set up
"""
import hashlib, json, os, re, shutil, subprocess, sys, tempfile, time
from pathlib import Path

import requests
from dotenv import load_dotenv

load_dotenv()
CACHE = Path("data/llm_cache")
CALLS = Path("data/llm_calls.jsonl")
MIN_GAP = 6.5            # seconds between Gemini calls, to stay under ~10 a minute
_last = 0.0


class LLMError(RuntimeError): pass


# the list each kind of prompt must return; anything else is rejected and asked again
WANT = {"words": "candidates", "clues": "clues", "review": "reviews", "reflect": "edits",
        "read": "memory", "play": "guesses"}


def shape(value, key):
    """Models sometimes wrap the object in a list, or drop the outer object. Return {key: [dicts]} or None."""
    if key is None: return value if isinstance(value, dict) else None
    if isinstance(value, dict): value = [value]
    elif not isinstance(value, list): return None
    rows = [v for v in value if isinstance(v, dict)]
    for v in rows:
        if isinstance(v.get(key), list): return {**v, key: [x for x in v[key] if isinstance(x, dict)]}
    if len(rows) > 1 and len(rows) == len(value): return {key: rows}      # bare list of the right rows
    return None


def parse_json(text, key=None):
    """Accept bare JSON, fenced JSON, or JSON with chatter around it, but only in the right shape."""
    text = re.sub(r"```(?:json)?", "", text).strip()
    dec = json.JSONDecoder()
    for i, ch in enumerate(text):
        if ch in "{[":
            try: good = shape(dec.raw_decode(text[i:])[0], key)
            except json.JSONDecodeError: continue
            if good is not None: return good
    raise LLMError(f"no JSON with '{key}' in reply: {text[:200]!r}")


def _gemini(prompt, model):
    global _last
    key = os.getenv("GEMINI_API_KEY")
    if not key: raise LLMError("GEMINI_API_KEY is empty")
    body = {"contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0, "responseMimeType": "application/json"}}
    for wait in (15, 30, 60, 90, 120, None):
        time.sleep(max(0, MIN_GAP - (time.time() - _last)))
        _last = time.time()
        try:
            r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                              headers={"x-goog-api-key": key}, json=body, timeout=180)
        except requests.RequestException as x:
            if wait is None: raise LLMError(f"Gemini connection failed: {type(x).__name__}")
            time.sleep(wait); continue
        if r.ok:
            try: return "".join(p.get("text", "") for p in r.json()["candidates"][0]["content"]["parts"])
            except (KeyError, IndexError): raise LLMError(f"Gemini gave no text: {r.text[:300]}")
        if r.status_code == 404:
            m = requests.get("https://generativelanguage.googleapis.com/v1beta/models?pageSize=200",
                             headers={"x-goog-api-key": key}, timeout=30)
            names = [x["name"][7:] for x in m.json().get("models", []) if "flash" in x["name"]] if m.ok else []
            raise LLMError(f"model '{model}' not found. Set GEMINI_MODEL in .env to one of: {names}")
        if r.status_code not in (429, 500, 502, 503, 504) or wait is None:
            raise LLMError(f"Gemini HTTP {r.status_code}: {r.text[:300]}")
        print(f"    Gemini {r.status_code}, waiting {wait}s"); time.sleep(wait)


def _run(cmd, prompt, cwd):
    # drop paid API keys so the CLI uses your plan login and can never bill you
    env = {k: v for k, v in os.environ.items()
           if k not in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "OPENAI_API_KEY", "CODEX_API_KEY")}
    exe = shutil.which(cmd[0])
    if not exe: raise LLMError(f"'{cmd[0]}' is not installed or not on PATH")
    try:
        p = subprocess.run([exe, *cmd[1:]], input=prompt, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", cwd=cwd, env=env, timeout=600)
    except subprocess.TimeoutExpired: raise LLMError(f"{cmd[0]} timed out")
    if p.returncode: raise LLMError(f"{cmd[0]} failed: {(p.stderr or p.stdout)[-400:]}")
    return p.stdout


def _claude(prompt, model):
    # empty folder + no tools: it can only use what is in the prompt
    with tempfile.TemporaryDirectory() as d:
        out = json.loads(_run(["claude", "-p", "--model", model, "--output-format", "json", "--tools", "",
                               "--strict-mcp-config", "--no-session-persistence", "--system-prompt",
                               "You are a careful crossword editor. Reply with JSON only."], prompt, d))
    if out.get("is_error"): raise LLMError(f"claude: {out.get('result')}")
    return out["result"]


def _codex(prompt, model):
    with tempfile.TemporaryDirectory() as d:
        last = Path(d) / "last.txt"
        cmd = ["codex", "exec", "--sandbox", "read-only", "--skip-git-repo-check", "--ephemeral",
               "--output-last-message", str(last)] + (["-m", model] if model else []) + ["-"]
        _run(cmd, prompt + "\n\nDo not run commands or read files. Reply with JSON only.", d)
        return last.read_text(encoding="utf-8")


BACKENDS = {"gemini": (_gemini, "GEMINI_MODEL", "gemini-3.5-flash-lite"),
            "claude": (_claude, "CLAUDE_MODEL", "sonnet"),
            "codex": (_codex, "CODEX_MODEL", "")}


def ask(prompt, backend, tag="", fresh=0):
    """Same prompt -> cached answer, so a crashed run resumes for free.
    Use fresh=1,2,... to get independent repeats."""
    fn, var, default = BACKENDS[backend]
    model = os.getenv(var) or default
    h = hashlib.sha256(json.dumps([backend, model, fresh, prompt]).encode()).hexdigest()[:24]
    f = CACHE / f"{h}.json"
    key = WANT.get(tag)
    if f.exists():
        saved = shape(json.loads(f.read_text(encoding="utf-8")), key)
        if saved is not None: return saved                 # else: saved before this check existed, ask again
    t = time.time()
    remind = f'\n\nReturn one complete JSON object whose key "{key}" holds the list.' if key else ""
    for attempt in (1, 2, 3):
        try: reply = parse_json(fn(prompt + (remind if attempt > 1 else ""), model), key); break
        except LLMError as x:
            if attempt == 3 or "no JSON" not in str(x): raise
            print(f"    {backend} sent a malformed reply, asking again")
    CACHE.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(reply, ensure_ascii=False), encoding="utf-8")
    with CALLS.open("a", encoding="utf-8") as log:
        log.write(json.dumps(dict(tag=tag, backend=backend, model=model, chars=len(prompt),
                                  seconds=round(time.time() - t, 1))) + "\n")
    return reply


if __name__ == "__main__":
    q = 'Reply with JSON {"answer": "..."}: a 6-letter cricket word for a dismissal, starting with W.'
    for name in sys.argv[1:] or BACKENDS:
        t = time.time()
        try: print(f"OK    {name:7} {ask(q, name, 'smoke', fresh=int(t))}  {time.time() - t:.1f}s")
        except Exception as x: print(f"FAIL  {name:7} {x}")
