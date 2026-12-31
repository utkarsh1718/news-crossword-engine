"""Whole pipeline with a fake LLM.  python -m tests.test_pipeline"""
import json, os, random, re, tempfile
from pathlib import Path
from unittest import mock
from check_puzzle import check
from crossword import creator, edition, learner, news, player, run
from tests.test_all import POOL

DAYS = ["2026-12-26", "2026-12-27", "2026-12-28", "2026-12-29"]
WIDE = POOL + """LEMON TIGER PLANET BRIDGE CASTLE GUITAR ORANGE SILVER WINTER ROCKET PIRATE MARKET GARDEN ISLAND
VIOLIN PENCIL CAMERA DRAGON FOREST HARBOR JACKET KETTLE LADDER MIRROR NEEDLE OYSTER PARROT RIBBON SADDLE TEMPLE
TUNNEL VELVET WALNUT ZEBRA ANCHOR BASKET CANDLE DESERT ENGINE FALCON""".split()
FILL = "the a of and to in on for with from that this it is was by at as after before".split()

def paper(day):
    rng, rows = random.Random(day), []
    pool = WIDE[:]; rng.shuffle(pool)
    for k, t in enumerate(news.TOPICS):
        mine = pool[k::3]                 # each topic has its own vocabulary
        for i in range(14):
            w = [rng.choice(mine).title() for _ in range(6)]
            f = lambda n: [rng.choice(FILL) for _ in range(n)]
            rows.append(dict(title=f"{w[0]} and {w[1]} number {i} {t}", url=f"http://{day}/{t}/{i}", source="ABC"[i % 3], topic=t,
                             published_date=day, text=" ".join(f(15) + [w[2]] + f(20) + [w[3]] + f(80) + [w[4]] + f(60) + [w[5]] + f(40))))
    return rows

class Fake:
    strict = .05
    def __init__(s): s.key, s.n, s.prompts, s.rng = {}, 0, [], random.Random(5)
    def __call__(s, prompt, backend, tag="", fresh=0):
        s.n += 1; s.prompts.append((tag, prompt))
        if tag == "words":
            out = []
            for ref, body in re.findall(r"\[(\w\d+)\] (.*?)(?=\n\n\[|\n\nReply)", prompt, re.S):
                out += [dict(answer=w, ref=ref, type=s.rng.choice(["common", "title", "name", None])) for w in edition.tokens(body) if w in WIDE]
            return {"candidates": out + [dict(answer="NOTTHERE", ref="S1"), dict(answer="X", ref="ZZ")]}
        if tag == "clues":
            res = []
            for i, a, head in re.findall(r"^(\d+[AD]) ([A-Z]+) \(.*?\nHeadline: (.*)$", prompt, re.M):
                s.key[c := f"Story clue {s.n} for slot {i}"] = a
                bad = s.rng.random()
                res.append(dict(id=i, clue=f"This is {a}" if bad < .05 else c, fact="made up fact that is false" if .05 < bad < .1 else head))
            return {"clues": res}
        if tag == "review": return {"reviews": [dict(id=i, ok=s.rng.random() > s.strict, problem="vague") for i in re.findall(r"^(\d+[AD]) answer", prompt, re.M)]}
        if tag == "reflect": return {"diagnosis": "d", "edits": [dict(op="add", rule=f"General rule {s.n}", route="story", evidence=[re.search(r"^(\d+[AD])", prompt, re.M)[1]]), dict(op="add", rule="No evidence", evidence=["99Z"])]}
        if tag == "read": return {"memory": [dict(ref="S1", facts=["one", 2])]}
        g = []
        for i, clue in re.findall(r"^(\d+[AD]) .*?(Story clue \d+ for slot \w+)", prompt, re.M):
            r = s.rng.random()
            g.append(dict(id=i, guess=s.key[clue].lower() if r < .55 else "ZZZ" if r < .7 else None, confidence=s.rng.choice([90, 60, "20", None])))
        return {"guesses": g + [dict(id="77A", guess="NOPE", confidence=99)]}

def test_play_rules():
    ed = [dict(title="h", topic=t, ref="S1", text="x") for t in news.TOPICS]
    words = [dict(id=f"{i}A", direction="across", row=i, col=1, answer=a, clue=f"c{i}", topic="other", source={}) for i, a in enumerate(["AAA", "BBB", "CCC", "DDD", "EEE"], 1)]
    pz = dict(words=words)
    assert not re.search(r"AAA|BBB|answer|topic|source", json.dumps(player.public_view(pz)))
    def go(persona, guesses):
        with mock.patch.object(player, "ask", lambda *a, **k: {"memory": []}):
            return player.play(player.public_view(pz), player.make_submit(pz), persona, ed, lambda p: {"guesses": guesses})
    r = go("sports_fan", [])
    assert r["gave_up"] and len(r["attempts"]) == 3 and r["words_solved"] == 0
    r = go("sports_fan", [dict(id="1A", guess="ZZZ", confidence=99), dict(id="2A", guess="ZZZ", confidence=98), dict(id="3A", guess="CCC", confidence=97)])
    assert [a["word"] for a in r["attempts"]] == ["1A", "2A", "3A", "4A", "5A"] and r["words_solved"] == 1 and not r["gave_up"], r
    r = go("entertainment_fan", [dict(id="1A", guess="TOOLONG", confidence=99)]); assert r["attempts"][0]["guess"] == "" and r["gave_up"]
    print("play rules: miss streaks, give-up, bad guesses, hidden answers OK")

def test_all_commands():
    fake = Fake()
    with tempfile.TemporaryDirectory() as d, mock.patch.object(news, "OUT", Path(d) / "data/news"), mock.patch.object(run, "OUT", Path(d) / "o"), mock.patch.object(creator, "REJECTED", Path(d) / "rej"), \
         mock.patch.object(run, "STATE", Path(d) / "o/s.json"), mock.patch.object(run, "LOG", Path(d) / "o/l.json"), \
         mock.patch.object(creator, "ask", fake), mock.patch.object(player, "ask", fake), mock.patch.object(learner, "ask", fake):
        for day in DAYS: news.save(paper(day))
        news.save(paper("2099-01-01"))
        try: edition.load("2099-01-01"); raise AssertionError("unfinished day was accepted")
        except SystemExit: pass
        first = edition.load(DAYS[0]); news.save([{**paper(DAYS[0])[0], "url": "http://late", "title": "Late story"}])
        assert edition.load(DAYS[0]) == first                # later collection cannot change it
        assert edition.SKIP.search("Cosmic rockin' | Brief letters") and not edition.SKIP.search("Agarkar's big 2027 wish")
        run.main(["trial", DAYS[0]]); run.main(["learn", *DAYS[:3]])
        log = json.loads(run.LOG.read_text()); assert len(log) == 3 and len(log[-1]["rulebook_after"]) == 3, log[-1]["rulebook_after"]
        run.main(["learn", *DAYS[:3]]); assert len(list(Path(d).glob('o-run-*/l.json'))) == 1 and len(json.loads(run.LOG.read_text())) == 3
        run.main(["final", DAYS[3]]); assert not check(json.loads((run.OUT / "final-1.json").read_text()))
        try: run.main(["final", DAYS[0]]); raise AssertionError("seen day was accepted")
        except SystemExit: pass
        run.compare([DAYS[3]], 2)
        fake.strict = .7                                     # a very strict editor must not stop the run
        for r in range(8): run.one(DAYS[r % 4], learner.new_state(), f'strict-{r}', r)
        fake.strict = .05
        # the final puzzle must equal seed 0 of the trained creator in structure and rules must reach the clue prompt
        assert any("General rule" in p for t, p in fake.prompts if t == "clues")
        for t, p in fake.prompts:
            if t in ("play", "read"): assert not re.search(r"defined|General rule|route", p)
        done = {r['seed']: r['words_solved'] for r in json.loads((run.OUT / 'comparison.json').read_text()) if r['creator'] == 'trained'}
        assert len(done) == 2
        print((run.OUT / "improvement_log.md").read_text()[:900])
    print(f"pipeline OK, {fake.n} fake calls")

if __name__ == "__main__":
    test_play_rules(); test_all_commands()
