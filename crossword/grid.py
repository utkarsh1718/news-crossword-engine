"""Build a 9x9 grid with exactly 8 connected words. No LLM involved.

build(candidates, quota) picks words so that each group gets its quota, e.g.
quota = {"headline": 5, "sports_article": 1, ...}. The creator decides the quota.
"""
import random

SIZE, WORDS = 9, 8


def _fit(cells, word, r, c, down, taken=frozenset()):
    """Number of crossings if the word fits here, else -1."""
    dr, dc = (1, 0) if down else (0, 1)
    end_r, end_c = r + dr * (len(word) - 1), c + dc * (len(word) - 1)
    if end_r >= SIZE or end_c >= SIZE: return -1
    if (r - dr, c - dc) in cells or (end_r + dr, end_c + dc) in cells: return -1
    crossings = 0
    for i, ch in enumerate(word):
        p = (r + dr * i, c + dc * i)
        if p in cells:
            if cells[p] != ch or (p, down) in taken: return -1   # clash, or on top of a parallel word
            crossings += 1
        elif (p[0] + dc, p[1] + dr) in cells or (p[0] - dc, p[1] - dr) in cells:
            return -1            # would touch another word and create a stray run
    return crossings if crossings < len(word) else -1


def _attempt(cands, quota, rng):
    left, cells, placed, used, taken = dict(quota), {}, [], set(), set()
    order = cands[:]
    rng.shuffle(order)
    if rng.random() < .8: order.sort(key=lambda c: -c.get("bonus", 0))   # words that already have a good clue
    progress = True
    while len(placed) < WORDS and progress:
        progress = False
        for cand in order:
            w, g = cand["answer"], cand.get("group")
            if left.get(g, 0) < 1 or any(w in u or u in w for u in used): continue   # no STRIKE + STRIKER
            if not placed:
                down = rng.random() < .5
                a, b = rng.randrange(SIZE), rng.randrange(SIZE - len(w) + 1)
                spots = [(0, b, a, True) if down else (0, a, b, False)]
            else:
                spots = []       # only positions where at least one letter matches
                for (pr, pc), ch in cells.items():
                    for i, x in enumerate(w):
                        if x != ch: continue
                        for d in (False, True):
                            if ((pr, pc), d) in taken: continue
                            r, c = (pr - i, pc) if d else (pr, pc - i)
                            if r < 0 or c < 0: continue
                            n = _fit(cells, w, r, c, d, taken)
                            if n > 0: spots.append((n, r, c, d))
                spots = sorted(set(spots))
            if not spots: continue
            best = max(s[0] for s in spots)
            _, r, c, down = rng.choice([s for s in spots if s[0] == best])
            for i, ch in enumerate(w):
                p = (r + i, c) if down else (r, c + i)
                cells[p] = ch; taken.add((p, down))
            placed.append((cand, r, c, down))
            used.add(w); left[g] -= 1; progress = True
            if len(placed) == WORDS: break
    return (cells, placed) if len(placed) == WORDS else None


def build(cands, quota=None, seed=0, tries=1500, keep=25):
    """Best of up to `keep` valid layouts (most crossings, preferring words with bonus=1), or None if none was found."""
    clean, seen = [], set()
    for c in cands:
        a = c["answer"]
        if a.isascii() and a.isalpha() and a.isupper() and 3 <= len(a) <= SIZE and a not in seen:
            seen.add(a); clean.append(c)
    if quota is None:
        clean = [{**c, "group": "any"} for c in clean]; quota = {"any": WORDS}
    if sum(quota.values()) != WORDS: raise ValueError(f"quota must add up to {WORDS}: {quota}")
    rng, found = random.Random(seed), []
    for _ in range(tries):
        got = _attempt(clean, quota, rng)
        if got: found.append(got)
        if len(found) >= keep: break
    if not found: return None
    cells, placed = max(found, key=lambda f: sum(len(p[0]["answer"]) + 5 * p[0].get("bonus", 0) for p in f[1]) - len(f[0]))
    return _export(cells, placed)


def _export(cells, placed):
    grid = ["".join(cells.get((r, c), "#") for c in range(SIZE)) for r in range(SIZE)]
    number = {p: i + 1 for i, p in enumerate(sorted({(r, c) for _, r, c, _ in placed}))}
    words = [{"id": f"{number[r, c]}{'D' if down else 'A'}", "direction": "down" if down else "across",
              "row": r + 1, "col": c + 1, **cand} for cand, r, c, down in placed]
    words.sort(key=lambda w: (int(w["id"][:-1]), w["id"][-1]))
    return {"grid": grid, "words": words}
