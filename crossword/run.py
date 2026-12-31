"""Commands (add nothing by hand between rounds):

  python -m crossword.run trial   2026-12-26                  one puzzle, nothing is learned or saved to the log
  python -m crossword.run learn   2026-12-26 ... 2026-12-30   the 5 self-improvement rounds
  python -m crossword.run final   2026-12-31 2027-01-01 2027-01-02
  python -m crossword.run compare 2026-12-31 2027-01-01 2027-01-02   untrained vs trained creator
"""
import hashlib, json, shutil, sys, time
from pathlib import Path
from statistics import mean

from check_puzzle import check
from . import learner
from .creator import backend, create
from .llm import LLMError
from .player import PERSONAS, play_all

OUT = Path("output")
STATE = OUT / "creator_state.json"
LOG = OUT / "improvement_log.json"
SHORT = {"sports_fan": "sports", "entertainment_fan": "entertainment", "current_affairs_fan": "current affairs"}


def dump(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")


def one(day, state, pid, seed=0, explore=0.0):
    t = time.time()
    print(f"\n{pid}: {day}\n  creating...", flush=True)
    puzzle, meta, edition = create(day, state, pid, seed, explore)
    mix = tuple(sorted((m["topic"], m["route"]) for m in meta.values()))
    expected = dict(zip(PERSONAS, (round(x, 2) for x in learner.score(state, mix)[1])))
    print("  playing...", flush=True)
    puzzle["plays"] = play_all(puzzle, edition)
    errs = check(puzzle)
    if errs: raise RuntimeError(f"{pid} fails check_puzzle.py: {errs}")
    show(puzzle, meta)
    print(f"  {time.time() - t:.0f}s")
    return puzzle, meta, mix, expected


def show(puzzle, meta):
    print("\n".join("    " + " ".join(r).replace("#", "·") for r in puzzle["grid"]))
    hit = {p["persona"]: {a["word"] for a in p["attempts"] if a["guess"] == next(w["answer"] for w in puzzle["words"] if w["id"] == a["word"])} for p in puzzle["plays"]}
    print("    solved by: S sports, E entertainment, C current affairs")
    for w in puzzle["words"]:
        m = meta[w["id"]]
        who = "".join(c if w["id"] in hit[p] else "-" for p, c in zip(PERSONAS, "SEC"))
        print(f"    {w['id']:>3} {w['answer']:9} {who}  {w['topic'][0].upper()}/{m['route']:8}  {w['clue']}")
    print("    " + ", ".join(f"{SHORT[p['persona']]} {p['words_solved']}/8{' (gave up)' if p['gave_up'] else ''}" for p in puzzle["plays"]))


def draw(day, r):
    """Random start for a day, fixed in advance by the date so nobody can pick a lucky one."""
    return int(hashlib.md5(f"{day}-{r}".encode()).hexdigest()[:6], 16)


def counts(puzzle): return {p["persona"]: p["words_solved"] for p in puzzle["plays"]}
def hits(c): return sum(5 <= n <= 6 for n in c.values())
def off(c): return sum(max(5 - n, n - 6, 0) for n in c.values())


def keep_old_run():
    """An earlier run is evidence: copy it aside before starting again."""
    if LOG.exists():
        n = 1
        while (to := OUT.with_name(f"{OUT.name}-run-{n}")).exists(): n += 1
        shutil.copytree(OUT, to)
        LOG.unlink()
        print(f"Kept the previous run in {to}")


def learn(days):
    keep_old_run()
    state, log = learner.new_state(), []
    dump(OUT / "states" / "round-0.json", state)
    for i, day in enumerate(days, 1):
        # try unfamiliar clue types early on, and stop experimenting by the last round
        puzzle, meta, mix, expected = one(day, state, f"round-{i}", seed=draw(day, 0), explore=0.03 * (len(days) - i) / max(1, len(days) - 1))
        before = learner.table(state)
        after = learner.observe(state, puzzle, meta)
        after, diagnosis, rule_changes = learner.reflect(state, after, puzzle, meta, backend())
        solved = counts(puzzle)
        rates = {k: f"{before.get(k, 'unknown')} -> {v}" for k, v in learner.table(after).items() if before.get(k) != v}
        log.append(dict(round=i, news_date=day, words_solved=solved, personas_on_target=hits(solved), words_off_target=off(solved),
                        chance_on_target_before_play=expected, clue_mix_used=learner.describe(mix),
                        creator_changed=dict(solve_rates_updated=rates, rulebook=rule_changes or ["No rule change"],
                                             clue_mix_it_now_prefers=learner.describe(learner.plan(after, seed=i)[0])),
                        diagnosis=diagnosis, rulebook_after=after["rules"]))
        state = after
        dump(OUT / "rounds" / f"round-{i}.json", puzzle)
        dump(OUT / "states" / f"round-{i}.json", state)
        dump(LOG, log); dump(STATE, state); write_md(log)
        print(f"  learned: {'; '.join(rule_changes) or 'no rule change'}")
    print("\nRound  " + "  ".join(f"{SHORT[p]:>15}" for p in PERSONAS) + "   on target")
    for r in log: print(f"{r['round']:>5}  " + "  ".join(f"{r['words_solved'][p]:>13}/8" for p in PERSONAS) + f"   {r['personas_on_target']}/3")
    print(f"\nSaved {LOG} and improvement_log.md")


def write_md(log):
    md = ["# Improvement log", "", "Written by the code after each round. Target: each persona solves 5 or 6 of 8.", "",
          "| Round | News date | Sports | Entertainment | Current affairs | On target |", "|---|---|---|---|---|---|"]
    md += [f"| {r['round']} | {r['news_date']} | " + " | ".join(str(r["words_solved"][p]) for p in PERSONAS) + f" | {r['personas_on_target']}/3 |" for r in log]
    for r in log:
        c = r["creator_changed"]
        md += ["", f"## Round {r['round']}", "", r["diagnosis"], "", "**What the creator changed**", ""]
        md += [f"- {x}" for x in c["rulebook"]] + [f"- Solve rate {k}: {v}" for k, v in c["solve_rates_updated"].items()]
        md += ["- Preferred mix now: " + ", ".join(f"{n} x {k}" for k, n in c["clue_mix_it_now_prefers"].items())]
    (OUT / "improvement_log.md").write_text("\n".join(md) + "\n", encoding="utf-8")


def trained():
    if not STATE.exists(): raise SystemExit("Run the learning rounds first.")
    return json.loads(STATE.read_text(encoding="utf-8"))


def final(days):
    state = trained()
    seen = {r["news_date"] for r in json.loads(LOG.read_text(encoding="utf-8"))} & set(days)
    if seen: raise SystemExit(f"The creator already learned from {sorted(seen)}. Use unseen days.")
    for i, day in enumerate(days, 1):
        puzzle, *_ = one(day, state, f"final-{i}", draw(day, 0))
        dump(OUT / f"final-{i}.json", puzzle)
    print("\nNow run: python check_puzzle.py output/final-1.json output/final-2.json output/final-3.json")


def compare(days, repeats=3):
    """Same days, same words available, same player. Both creators get the same random starts.
    Repeat 0 of 'trained' is the official final puzzle."""
    rows = []
    for name, state in (("untrained", learner.new_state()), ("trained", trained())):
        for day in days:
            for seed in range(repeats):
                puzzle, *_ = one(day, state, f"{name}-{day}-{seed}", draw(day, seed))
                rows.append(dict(creator=name, news_date=day, seed=seed, words_solved=counts(puzzle)))
                dump(OUT / "comparison.json", rows)
    print(f"\n{'creator':10} {'personas on target':>19} {'puzzles with all 3':>19} {'avg words off target':>21}")
    for name in ("untrained", "trained"):
        c = [r["words_solved"] for r in rows if r["creator"] == name]
        print(f"{name:10} {sum(map(hits, c)):>12} of {3 * len(c):<3} {sum(hits(x) == 3 for x in c):>12} of {len(c):<3} {mean(off(x) / 3 for x in c):>21.2f}")


def main(argv):
    if len(argv) < 2 or argv[0] not in ("trial", "learn", "final", "compare"): raise SystemExit(__doc__)
    cmd, days = argv[0], argv[1:]
    if cmd == "trial":
        puzzle, *_ = one(days[0], learner.new_state(), "trial"); dump(OUT / "trial.json", puzzle)
    else: {"learn": learn, "final": final, "compare": compare}[cmd](days)


if __name__ == "__main__":
    try: main(sys.argv[1:])
    except (LLMError, RuntimeError) as x:
        raise SystemExit(f"\nSTOPPED: {x}\nRun the same command again. Finished steps are saved, so it continues from here.")
