"""The player agent. FROZEN: do not change it once the learning rounds start.

It reads the paper first, writes down what it remembers, then plays from memory.
It is given only public_view(puzzle) and a submit() function that says right or wrong,
so the answers are never in its prompt. It keeps nothing between puzzles."""
import json, re
from .llm import ask

PERSONAS = {
    "sports_fan": dict(topic="sports", limit=3, who="a sports fan who follows cricket, football and other sports"),
    "entertainment_fan": dict(topic="entertainment", limit=4, who="an entertainment fan who follows films, music and celebrities"),
    "current_affairs_fan": dict(topic="current_affairs", limit=6, who="a current affairs fan who follows politics, business and tech"),
}
PASSES, SURE = 3, 50

READ = """You are {who}. This morning you read these articles once, at normal speed.
For each one, note what an ordinary reader would still remember this evening: at most 4 short facts,
main points first. Keep names if they matter to the story. Leave out small details people forget.

{articles}

Reply with JSON only: {{"memory": [{{"ref": "S1", "facts": ["...", "..."]}}]}}"""

PLAY = """You are {who}. It is evening and you are solving a small crossword about today's news, from memory.

WHAT YOU REMEMBER FROM THE ARTICLES YOU READ
{memory}

OTHER HEADLINES YOU GLANCED AT (you did not open these)
{headlines}

CLUES STILL TO SOLVE (pattern: _ is an unknown letter)
{clues}

Play as this person would. Use what you remember, the headlines and everyday knowledge.
You are not an expert on topics you do not follow. If nothing comes to mind, leave the guess empty.
A guess must be one word that fits the pattern exactly.

Reply with JSON only: {{"guesses": [{{"id": "1A", "guess": "WORD or empty", "confidence": 0-100}}]}}"""


def public_view(puzzle):
    """Everything a player may see. No answers, topics or sources."""
    return [dict(id=w["id"], direction=w["direction"], row=w["row"], col=w["col"],
                 length=len(w["answer"]), clue=w["clue"]) for w in puzzle["words"]]


def make_submit(puzzle):
    key = {w["id"]: w["answer"] for w in puzzle["words"]}
    return lambda wid, guess: key[wid] == guess


def _cells(v):
    return [(v["row"] + i * (v["direction"] == "down"), v["col"] + i * (v["direction"] == "across")) for i in range(v["length"])]


def _remember(who, topic, edition):
    own = [a for a in edition if a["topic"] == topic]
    text = "\n\n".join(f"[{a['ref']}] {a['title']}\n{a['text']}" for a in own)
    facts = {}
    for m in ask(READ.format(who=who, articles=text), "gemini", "read")["memory"]:
        f = m.get("facts") or []
        facts[str(m.get("ref")).strip("[] ")] = [f] if isinstance(f, str) else list(f)
    missing = [a["ref"] for a in own if a["ref"] not in facts]
    if len(missing) > len(own) // 3: print(f"    note: the {topic} reader remembered nothing from {len(missing)} of {len(own)} articles")
    return "\n".join(f"- {a['title']}: " + "; ".join(map(str, facts.get(a["ref"], [])[:4])) for a in own)


def play(view, submit, persona, edition, asker=None):
    me, asker = PERSONAS[persona], asker or (lambda prompt: ask(prompt, "gemini", "play"))
    memory = _remember(me["who"], me["topic"], edition)
    headlines = "\n".join(f"- {a['title']}" for a in edition if a["topic"] != me["topic"])
    letters, solved, wrong, held, attempts, streak = {}, set(), {}, {}, [], 0

    def attempt(v, guess):
        nonlocal streak
        attempts.append({"word": v["id"], "guess": guess})
        if guess and submit(v["id"], guess):
            solved.add(v["id"]); streak = 0
            letters.update(zip(_cells(v), guess))
        else:
            streak += 1
            wrong.setdefault(v["id"], set()).add(guess)
        return streak >= me["limit"]

    def result(gave_up):
        return dict(persona=persona, attempts=attempts, gave_up=gave_up, words_solved=len(solved))

    seen = None
    for _ in range(PASSES):
        left = [v for v in view if v["id"] not in solved]
        pattern = {v["id"]: "".join(letters.get(c, "_") for c in _cells(v)) for v in left}
        if not left or pattern == seen: break              # no new letters: nothing more to go on
        seen = pattern
        lines = []
        for v in left:
            bad = sorted(g for g in wrong.get(v["id"], ()) if g)
            lines.append(f"{v['id']} ({v['length']} letters) {' '.join(pattern[v['id']])}  {v['clue']}" + (f"  [not {', '.join(bad)}]" if bad else ""))
        reply = asker(PLAY.format(who=me["who"], memory=memory, headlines=headlines, clues="\n".join(lines)))
        by_id = {v["id"]: v for v in left}
        ranked = []
        for g in reply.get("guesses", []):
            v = by_id.pop(g.get("id"), None)
            word = re.sub(r"[^A-Z]", "", str(g.get("guess") or "").upper())
            if v and re.fullmatch(pattern[v["id"]].replace("_", "[A-Z]"), word) and word not in wrong.get(v["id"], ()):
                try: ranked.append((float(g.get("confidence") or 0), v, word))
                except (TypeError, ValueError): ranked.append((0, v, word))
        for conf, v, word in sorted(ranked, key=lambda x: -x[0]):     # surest first, like a person
            pat = "".join(letters.get(c, ".") for c in _cells(v))
            if conf < SURE or not re.fullmatch(pat, word): held[v["id"]] = word; continue
            if attempt(v, word): return result(True)
    for v in view:                                         # last look at anything never tried
        if v["id"] in solved or v["id"] in wrong: continue
        word = held.get(v["id"], "")
        if not re.fullmatch("".join(letters.get(c, ".") for c in _cells(v)), word): word = ""
        if attempt(v, word): return result(True)
    return result(False)


def play_all(puzzle, edition):
    view, submit = public_view(puzzle), make_submit(puzzle)
    return [play(view, submit, p, edition) for p in PERSONAS]
