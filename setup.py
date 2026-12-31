"""One-step setup. Run:  py setup.py

Creates the virtual environment, installs packages, asks for your two keys,
tests the models and collects the news. Safe to run again at any time.
Everything shown in the checks is also saved to setup_report.txt (never your keys).
"""
import getpass, os, shutil, subprocess, sys, venv
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent
os.chdir(ROOT)
PY = ROOT / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
KEYS = {"GEMINI_API_KEY": "Gemini key", "GUARDIAN_API_KEY": "Guardian key"}
report, secrets = [], []


def say(text=""):
    for value in secrets: text = text.replace(value, "[key hidden]")
    print(text, flush=True); report.append(text)


def read_env():
    return dict(l.split("=", 1) for l in Path(".env").read_text(encoding="utf-8").splitlines()
                if "=" in l and not l.startswith("#"))


def ask_keys():
    if not Path(".env").exists(): shutil.copy(".env.example", ".env")
    for name, label in KEYS.items():
        if read_env().get(name, "").strip(): say(f"  {label}: already saved"); continue
        print(f"  Paste your {label} and press Enter (it stays hidden; Enter alone skips)")
        value = getpass.getpass("  > ").strip().strip("\"'")
        if value:
            lines = [f"{name}={value}" if l.startswith(name + "=") else l
                     for l in Path(".env").read_text(encoding="utf-8").splitlines()]
            Path(".env").write_text("\n".join(lines) + "\n", encoding="utf-8")
        say(f"  {label}: {'saved (' + str(len(value)) + ' characters)' if value else 'SKIPPED'}")
    secrets.extend(v.strip() for k, v in read_env().items() if k in KEYS and v.strip())


def run(*args):
    """Run a module in the virtual environment, showing and recording its output."""
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"}
    p = subprocess.Popen([str(PY), "-m", *args], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         text=True, encoding="utf-8", errors="replace", env=env)
    for line in p.stdout: say(line.rstrip())
    return p.wait()


def main():
    if sys.version_info < (3, 10): sys.exit(f"Python 3.10 or newer is needed; this is {sys.version.split()[0]}")
    say(f"1. Python {sys.version.split()[0]} on {sys.platform}")
    if not PY.exists(): venv.create(ROOT / ".venv", with_pip=True)
    print("2. Installing packages (a minute or two)...", flush=True)
    if run("pip", "install", "-q", "--disable-pip-version-check", "-r", "requirements.txt"):
        sys.exit("Package install failed. Send me the lines above.")
    say("2. Packages installed")
    say("3. Keys"); ask_keys()
    say(f"4. Claude Code: {'found' if shutil.which('claude') else 'NOT FOUND - install it, then open a new PowerShell window'}")
    backends = ["gemini", "claude"] + (["codex"] if shutil.which("codex") else [])
    say("5. Testing models"); run("crossword.llm", *backends)
    end = date.today() - timedelta(days=1)
    say(f"6. Collecting news up to {end} (several minutes)")
    run("crossword.news", str(min(date(2026, 12, 26), end)), str(end))


if __name__ == "__main__":
    try: main()
    finally:
        Path("setup_report.txt").write_text("\n".join(report) + "\n", encoding="utf-8")
        print("\nSaved to setup_report.txt")
