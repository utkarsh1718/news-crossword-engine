"""The creator agent: a day's news + what it has learned -> a valid crossword.

1. find words   LLM proposes answers from the articles; code checks each really appears there
2. plan         code picks the clue mix most likely to put all three fans on 5-6 (learner.plan)
3. grid         code places 8 of the words to match that mix (grid.build)
4. clues        LLM writes them using the learned rulebook; code and a separate editor pass check them"""
import json, os, re
from collections import Counter
from pathlib import Path
from . import edition as ed, grid, learner
from .llm import ask

REJECTED, ATTEMPTS = Path("data/rejected_clues.jsonl"), 20

WORDS = """You pick answers for a news crossword. Articles are below.
Choose 32 single words that would make satisfying crossword answers. Give each a type, about a third of each:
- "common": an everyday dictionary word or a world-famous name. Anyone could get it from a plain description alone.
- "title": a name or specific word that appears in the article's HEADLINE.
- "name": a person, team, film, place, product or company named in the article text but NOT in its headline, and
  known mainly to people who follow this topic or read this story.

Rules:
- 3 to 9 letters, one word, spelt exactly as in the article.
- Spread them over as many articles as possible, at most 4 per article.
- Prefer the day's bigger, more interesting stories over minor notices, listings and readers' letters.
- Pick words at the heart of the story, that a reader would connect with it. No passing comparisons or side remarks,
  no dull words (said, year, people), no initialisms.
- Leave out deaths, violence, abuse, accidents and court cases: this is a fun daily game.

{articles}

Reply with JSON only: {{"candidates": [{{"answer": "WORD", "ref": "S1", "type": "common|title|name"}}]}}"""

ROUTE_GUIDE = """- "defined": give a plain description that leads anyone to the answer, with a light link to the story. It must be
  solvable without having read the news.
- "headline": point to the story using only what the headline says. A person who saw the headline can get it.
- "story": point to the main thing that happened, as told in the article. Only someone who read it can get it.
- "detail": point to a smaller but interesting detail in the article. Only a careful reader can get it.
For headline, story and detail: give NO dictionary meaning, NO well-known biography or fame, NO first name or other half
of the name, and NO spelling help. The only way in is knowing this story."""

CLUES = """You write clues for a daily news crossword that people play for fun on their phone.
Write one clue for each answer, about that story from today's news. Each answer has a route, which is the way
the clue must lead to the answer:
{guide}

Always: at most 12 words; true according to the article; include one concrete detail so that only the given answer
fits; make sense without the article; never use the answer or a form of it; no anagrams or letter puzzles;
no "today", "article" or newspaper names; natural wording with a bit of life.
Keep it light: never mention death, war crimes, illness, abuse or tragedy, even if the story does.
{rules}
{notes}
ANSWERS
{items}

Reply with JSON only: {{"clues": [{{"id": "1A", "clue": "...", "fact": "sentence copied exactly from the headline or article"}}]}}"""

REVIEW = """You are the strict editor of a news crossword. Check each clue against its source text and its route:
{guide}

Reject a clue only for a real problem:
- it breaks its route: a "defined" clue that needs the news, or a headline, story or detail clue that a well-informed
  person could solve WITHOUT knowing this story
- it is false or unsupported, or so vague that another person, place or word would fit
- it uses the answer, uses letter puzzles, reads badly, or mentions death, war crimes, illness, abuse or tragedy

{items}

Reply with JSON only: {{"reviews": [{{"id": "1A", "ok": true, "problem": ""}}]}}"""


def backend():
    return os.getenv("CREATOR_BACKEND") or "claude"


def word_bank(edition):
    """All usable answers for the day, sorted into the pools that the clue routes draw from."""
    bank, titles = {}, Counter(t for a in edition for t in set(ed.tokens(a["title"])))
    for topic in ed.TOPICS:
        own = {a["ref"]: a for a in edition if a["topic"] == topic}
        text = "\n\n".join(f"[{r}] {a['title']}\n{a['text']}" for r, a in own.items())
        for c in ask(WORDS.format(articles=text), backend(), "words").get("candidates", []):
            w, a = str(c.get("answer", "")).strip().upper(), own.get(c.get("ref"))
            if not a or not re.fullmatch(r"[A-Z]{3,9}", w) or w in bank: continue
            in_title, in_body = w in ed.tokens(a["title"]), w in ed.tokens(a["text"])
            if not (in_title or in_body): continue         # not really in the article
            if c.get("type") == "common": place = "common"
            elif in_title: place = "title"
            elif titles[w]: continue                       # in someone else's headline: unclear signal
            else: place = "body"
            bank[w] = dict(answer=w, topic=topic, pool=place, ref=a["ref"])
    return list(bank.values())


def clue_problem(clue, answer):
    low = re.sub(r"[^a-z]", "", clue.lower())
    if answer.lower() in low: return "contains the answer"
    if len(answer) >= 5 and any(t[:5] == answer[:5] for t in ed.tokens(clue)): return "uses a form of the answer"
    if not 3 <= len(clue.split()) <= 15: return "must be 3 to 12 words"


def write_clues(words, by_ref, rules):
    """Returns ({id: clue}, {id: problem}) after up to 3 tries."""
    good, notes = {}, {}
    for _ in range(3):
        todo = [w for w in words if w["id"] not in good]
        if not todo: break
        items = "\n\n".join(f"{w['id']} {w['answer']} ({len(w['answer'])}) route: {w['route']}\n"
                            f"Headline: {by_ref[w['ref']]['title']}\nText: {_excerpt(by_ref[w['ref']]['text'], w['answer'])}" for w in todo)
        fix = "Fix these problems from the last draft:\n" + "\n".join(f"- {i}: {p}" for i, p in notes.items()) + "\n" if notes else ""
        learned = "Rules learned from past players ([route] shows where each applies):\n" + "\n".join(f"- {r}" for r in rules) + "\n" if rules else ""
        got = {c.get("id"): c for c in ask(CLUES.format(guide=ROUTE_GUIDE, rules=learned, notes=fix, items=items), backend(), "clues").get("clues", [])}
        notes, draft = {}, {}
        for w in todo:
            c = got.get(w["id"]) or {}
            clue, a = " ".join(str(c.get("clue", "")).split()), by_ref[w["ref"]]
            fact = " ".join(ed.tokens(str(c.get("fact", ""))))
            problem = clue_problem(clue, w["answer"])
            if not problem and (len(fact) < 12 or fact not in " ".join(ed.tokens(a["title"] + " " + a["text"]))):
                problem = "the fact was not copied exactly from the source"
            if problem: notes[w["id"]] = problem
            else: draft[w["id"]] = clue
        if draft:
            items = "\n\n".join(f"{w['id']} answer {w['answer']}, route {w['route']}, clue: {draft[w['id']]}\nHeadline: {by_ref[w['ref']]['title']}\n"
                                f"Text: {_excerpt(by_ref[w['ref']]['text'], w['answer'])}" for w in todo if w["id"] in draft)
            verdict = {r.get("id"): r for r in ask(REVIEW.format(guide=ROUTE_GUIDE, items=items), backend(), "review").get("reviews", [])}
            for i, clue in draft.items():
                r = verdict.get(i, {})
                if r.get("ok") is True: good[i] = clue
                else: notes[i] = f"\"{clue}\" was rejected: {r.get('problem') or 'not approved'}"
    return good, notes


def _excerpt(text, word, size=130):
    toks = text.split()
    at = next((i for i, t in enumerate(toks) if word in ed.tokens(t)), 0)
    return " ".join(toks[max(0, min(at - size // 2, len(toks) - size)):][:size])


def _assign(words, mix, approved):
    """Give each word a route from the mix, keeping any clue that was already approved."""
    routes = {}
    for c in mix: routes.setdefault(learner.pool(c), []).append(c[1])
    out = {}
    for w in words:
        r = next((r for r in routes[w["group"]] if (w["answer"], r) in approved), None)
        if r: routes[w["group"]].remove(r); out[w["id"]] = r
    return [{**w, "route": out.get(w["id"]) or routes[w["group"]].pop()} for w in words]


def _note(day, rows):
    """Rejected clues, kept for debugging."""
    REJECTED.parent.mkdir(parents=True, exist_ok=True)
    with REJECTED.open("a", encoding="utf-8") as f:
        for r in rows: f.write(json.dumps({"day": day, **r}, ensure_ascii=False) + "\n")


def create(day, state, puzzle_id, seed=0, explore=0.0):
    """Returns (puzzle without plays, meta, edition). meta holds the clue type of each word."""
    edition = ed.load(day)
    by_ref = {a["ref"]: a for a in edition}
    bank, banned, approved, mix = word_bank(edition), set(), {}, None
    for attempt in range(ATTEMPTS):
        usable = [w for w in bank if w["answer"] not in banned]
        capacity = Counter((w["topic"], w["pool"]) for w in usable)
        has_clue = {answer for answer, _ in approved}
        built, wanted = None, [mix] if mix else []         # keep the same plan while swapping words
        for relax in (0, 1, 2):
            for mix in wanted + learner.plan(state, seed, explore, capacity, relax=relax):
                quota = Counter(learner.pool(c) for c in mix)
                built = grid.build([{**w, "group": (w["topic"], w["pool"]), "bonus": int(w["answer"] in has_clue)}
                                    for w in usable if (w["topic"], w["pool"]) in quota],
                                   quota, seed=seed + 1000 * attempt, tries=250, keep=10)
                if built: break
            if built: break
        if not built: raise RuntimeError(f"{day}: no grid fits. The day has only {len(usable)} usable words: {dict(capacity)}")
        words = _assign(built["words"], mix, approved)
        todo = [w for w in words if (w["answer"], w["route"]) not in approved]
        clues, problems = write_clues(todo, by_ref, state["rules"])
        approved.update({(w["answer"], w["route"]): clues[w["id"]] for w in todo if w["id"] in clues})
        bad = [w["answer"] for w in todo if w["id"] not in clues]
        if not bad: break
        print(f"    no good clue for {', '.join(bad)}: swapping"); banned.update(bad)
        _note(day, [dict(answer=w["answer"], route=w["route"], problem=problems.get(w["id"], "")) for w in todo if w["id"] not in clues])
    else: raise RuntimeError(f"{day}: could not write 8 good clues in {ATTEMPTS} tries")
    clues = {w["id"]: approved[w["answer"], w["route"]] for w in words}
    puzzle = dict(puzzle_id=puzzle_id, news_date=day, grid=built["grid"], words=[
        dict(id=w["id"], direction=w["direction"], row=w["row"], col=w["col"], answer=w["answer"], clue=clues[w["id"]],
             topic=w["topic"], source=dict(title=by_ref[w["ref"]]["title"], url=by_ref[w["ref"]]["url"], published_date=day)) for w in words])
    meta = {w["id"]: dict(topic=w["topic"], route=w["route"]) for w in words}
    return puzzle, meta, edition
