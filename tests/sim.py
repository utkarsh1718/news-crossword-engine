"""Does the learner really learn? Synthetic fans with hidden solve rates, no LLM.  python -m tests.sim"""
import random, sys, time
from statistics import mean
from crossword import learner
from crossword.player import PERSONAS

WORLDS = {  # chance to solve each route for own topic / other topics
    "sharp":  {"headline": (.97, .95), "defined": (.95, .95), "story": (.9, .08), "detail": (.55, .04)},
    "as v1":  {"headline": (.99, .97), "defined": (.85, .85), "story": (.85, .3), "detail": (.5, .15)},
    "leaky":  {"headline": (.97, .95), "defined": (.9, .9), "story": (.9, .5), "detail": (.7, .35)}}

def truth(world, persona, t, r):
    return world[r][0 if PERSONAS[persona]["topic"] == t else 1]

def outcome(world, mix, rng):
    return {p: [rng.random() < truth(world, p, *c) for c in mix] for p in PERSONAS}

def true_score(world, mix): return mean(learner.in_target([truth(world, p, *c) for c in mix]) for p in PERSONAS)

def fake_puzzle(mix, res):
    words = [dict(id=str(i), answer="A") for i in range(8)]
    return dict(words=words, plays=[dict(persona=p, attempts=[dict(word=str(i), guess="A" if h else "") for i, h in enumerate(r)]) for p, r in res.items()]), \
           {str(i): dict(topic=c[0], route=c[1]) for i, c in enumerate(mix)}

if __name__ == "__main__":
    runs = 12
    for name, world in WORLDS.items():
        curve = [[] for _ in range(6)]
        for r in range(runs):
            rng, state = random.Random(r), learner.new_state()
            for i in range(1, 6):
                curve[i - 1].append(true_score(world, learner.plan(state, r * 10)[0]))
                mix = learner.plan(state, r * 10 + i, .03 * (5 - i) / 4)[0]
                state = learner.observe(state, *fake_puzzle(mix, outcome(world, mix, rng)))
            curve[5].append(true_score(world, learner.plan(state, r * 10)[0]))
        print(f"{name:7} true chance a fan lands on 5-6, after 0..5 rounds: " + "  ".join(f"{mean(c):.2f}" for c in curve))
