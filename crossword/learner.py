"""What the creator knows about its players, and how it learns it.

Memory is one JSON state:
  stats  how often each kind of clue was solved, per persona (numbers, updated by code)
  rules  a short rulebook on clue writing, per clue route (words, edited by the LLM, checked by code)

A route is HOW a clue leads to its answer. It starts empty: every route is assumed 50/50 for everyone.
(Version 1 used where the word sat in the article instead. That did not predict who solves a clue.)"""
import json, random
from collections import Counter
from .edition import TOPICS, tokens
from .llm import ask
from .player import PERSONAS

# route -> the pool of words it can use (see creator.word_bank)
ROUTES = {"defined": "common",     # a plain description leads to the answer; the news is a bonus
          "headline": "title",     # only the headline's story leads there
          "story": "body",         # only the main point of the article leads there
          "detail": "body"}        # only a smaller detail of the article leads there
CELLS = [(t, r) for t in TOPICS for r in ROUTES]
MAX_RULES, LOW, HIGH = 8, 5, 6
FADE = 0.85                        # older rounds count a little less, because the rulebook changes the clues


def pool(cell):
    return cell[0], ROUTES[cell[1]]


def new_state():
    return {"round": 0, "stats": {}, "rules": []}


def _cell(persona, topic, route):
    rel = "own" if PERSONAS[persona]["topic"] == topic else "other"
    return f"{route}/{rel}"


def p_solve(state, persona, topic, route):
    """Chance this persona solves this route of clue: pooled over personas, then nudged by its own record."""
    rec = state["stats"].get(_cell(persona, topic, route), {})
    s, n = (sum(v[i] for v in rec.values()) for i in (0, 1))
    pooled = (s + 1) / (n + 2)
    ps, pn = rec.get(persona, (0, 0))
    return (ps + 3 * pooled) / (pn + 3)


def in_target(ps):
    """Chance of solving 5 or 6 when word i is solved with chance ps[i]."""
    d = [1.0]
    for p in ps:
        d = [(d[i] * (1 - p) if i < len(d) else 0) + (d[i - 1] * p if i else 0) for i in range(len(d) + 1)]
    return sum(d[LOW:HIGH + 1])


def score(state, mix):
    each = [in_target([p_solve(state, p, *c) for c in mix]) for p in PERSONAS]
    return sum(each) / 3 + min(each) / 3, each


def plan(state, seed=0, explore=0.0, capacity=None, top=60, relax=0):
    """Best 8-clue mixes, best first. capacity = how many words exist per (topic, pool).
    relax 0-2 loosens the variety and spare-word limits for days with little usable news."""
    rng = random.Random(seed)
    tried = {c: sum(v[1] for v in state["stats"].get(c, {}).values()) for c in {_cell(p, *c) for p in PERSONAS for c in CELLS}}

    def ok(mix):
        if any(sum(c[0] == t for c in mix) < 2 - relax for t in TOPICS): return False
        if capacity is None: return True
        need = Counter(pool(c) for c in mix)
        return all(n <= capacity.get(g, 0) // (1 if relax else 2) for g, n in need.items())

    def value(mix):
        fresh = {r for _, r in mix if tried.get(f"{r}/other", 0) < 6}
        return score(state, mix)[0] + explore * len(fresh)

    found = {}
    for _ in range(25):
        for _ in range(400):
            mix = tuple(sorted(rng.choice(CELLS) for _ in range(8)))
            if ok(mix): break
        else: continue
        best = value(mix)
        while True:
            moves = [tuple(sorted(mix[:i] + (c,) + mix[i + 1:])) for i in range(8) for c in CELLS if c != mix[i]]
            rng.shuffle(moves)
            better = next(((v, m) for m in moves if ok(m) and (v := value(m)) > best + 1e-9), None)
            found[mix] = best
            if not better: break
            best, mix = better
    order = list(found); rng.shuffle(order)
    return sorted(order, key=lambda m: -found[m])[:top]


def observe(state, puzzle, meta):
    """Add one round of plays. Words nobody reached before giving up are not counted."""
    s = json.loads(json.dumps(state))
    for by_persona in s["stats"].values():
        for p, (hit, n) in by_persona.items(): by_persona[p] = [round(hit * FADE, 3), round(n * FADE, 3)]
    for play in puzzle["plays"]:
        for wid in {a["word"] for a in play["attempts"]}:
            answer = next(w["answer"] for w in puzzle["words"] if w["id"] == wid)
            hit = any(a["word"] == wid and a["guess"] == answer for a in play["attempts"])
            m = meta[wid]
            rec = s["stats"].setdefault(_cell(play["persona"], m["topic"], m["route"]), {}).setdefault(play["persona"], [0, 0])
            rec[0] = round(rec[0] + hit, 3); rec[1] = round(rec[1] + 1, 3)
    s["round"] += 1
    return s


REFLECT = """You improve a news crossword creator. Three fans played its latest puzzle. Each should solve 5 or 6 of 8.

Every clue has a route, and a planner mixes routes using how often each fan solves them:
- defined: a plain description leads to the answer, news or not
- headline: only the story in the headline leads there
- story: only the article's main point leads there
- detail: only a smaller detail of the article leads there

The planner needs each route to behave the same way every day. If a story or detail clue also has an easy
description, or a defined clue needs the news, the planner's numbers stop working. You edit the writer's rulebook.

RULEBOOK NOW
{rules}

THIS ROUND ("chance" is what the planner expected before play)
{table}

Solved: {solved}

Find the clues whose result differed most from the expected chance, or that were unfair. Say why, from the clue's
wording and the guesses. Propose at most 2 edits. Each rule applies to one route (or "all"), is under 25 words,
is general (no names or facts from this puzzle), and tells the writer what to do. Do not suggest anagrams or letter
puzzles. Remove or replace a rule if these plays show it is not helping. No edit is fine if the evidence is weak.

Reply with JSON only: {{"diagnosis": "one or two sentences", "edits": [{{"op": "add|replace|remove", "number": 1,
"route": "defined|headline|story|detail|all", "rule": "...", "evidence": ["1A"]}}]}}"""


def reflect(before, state, puzzle, meta, backend):
    """before = what the creator believed when it made the puzzle; state = after counting the plays."""
    rows = []
    for w in puzzle["words"]:
        m = meta[w["id"]]
        plays = []
        for p in puzzle["plays"]:
            g = [a["guess"] or "(empty)" for a in p["attempts"] if a["word"] == w["id"]]
            chance = p_solve(before, p["persona"], m["topic"], m["route"])
            plays.append(f"{p['persona']} (chance {chance:.0%}): {' then '.join(g) if g else 'not reached'}")
        rows.append(f"{w['id']} {w['answer']} | {w['topic']}, {m['route']} | {w['clue']} | " + "; ".join(plays))
    solved = ", ".join(f"{p['persona']} {p['words_solved']}/8" + (" (gave up)" if p["gave_up"] else "") for p in puzzle["plays"])
    numbered = "\n".join(f"{i + 1}. {r}" for i, r in enumerate(state["rules"])) or "(empty)"
    out = ask(REFLECT.format(rules=numbered, table="\n".join(rows), solved=solved), backend, "reflect")
    rules, changes, ids = list(state["rules"]), [], set(meta)
    answers = {w["answer"] for w in puzzle["words"]}
    for e in out.get("edits", [])[:2]:
        op, text, n = e.get("op"), " ".join(str(e.get("rule") or "").split()), e.get("number")
        route = e.get("route") if e.get("route") in ROUTES else "all"
        rule = f"[{route}] {text}"
        old = state["rules"][n - 1] if isinstance(n, int) and 1 <= n <= len(state["rules"]) else None
        ev = e.get("evidence") or []
        if not set([ev] if isinstance(ev, str) else map(str, ev)) & ids: continue      # must point at real plays
        if op != "remove" and (not text or len(text.split()) > 30 or set(tokens(text)) & answers): continue
        if op == "add" and rule not in rules and len(rules) < MAX_RULES: rules.append(rule); changes.append(f"Added rule: {rule}")
        elif op == "replace" and old in rules: rules[rules.index(old)] = rule; changes.append(f"Replaced rule: {old} -> {rule}")
        elif op == "remove" and old in rules: rules.remove(old); changes.append(f"Removed rule: {old}")
    return {**state, "rules": rules}, out.get("diagnosis", ""), changes


def table(state):
    """Learned solve rates in readable form, e.g. {'story/own': '83%'}"""
    out = {}
    for c, r in sorted(state["stats"].items()):
        s, n = sum(v[0] for v in r.values()), sum(v[1] for v in r.values())
        out[c] = f"{s / n:.0%}"
    return out


def describe(mix):
    return {f"{t}/{r}": n for (t, r), n in sorted((c, mix.count(c)) for c in set(mix))}
