# News crossword engine that learns

Two agents. The **creator** turns a day's news into a 9x9, 8-word crossword and updates itself
from play results. The **player** plays it as three fans and never changes.

## Setup (Windows)

    py setup.py

Needs Python 3.10+, Claude Code signed in with a Claude plan (creator) and a free Gemini API key (player).
Keys live only in `.env`. Set `CREATOR_BACKEND=gemini` in `.env` to run without Claude Code.

## Run

    .venv\Scripts\python -m crossword.news  2026-12-26 2027-01-02
    .venv\Scripts\python -m crossword.run learn   2026-12-26 2026-12-27 2026-12-28 2026-12-29 2026-12-30
    .venv\Scripts\python -m crossword.run final   2026-12-31 2027-01-01 2027-01-02
    .venv\Scripts\python -m crossword.run compare 2026-12-31 2027-01-01 2027-01-02
    .venv\Scripts\python check_puzzle.py output/final-1.json output/final-2.json output/final-3.json

Model replies are cached in `data/`, so an interrupted run resumes where it stopped.

## How it works

| File | Job |
|---|---|
| `news.py`, `edition.py` | collect the news; fix the day's 'newspaper' both agents see |
| `creator.py` | find words, plan the clue mix, build the grid, write and check clues |
| `player.py` | read, remember, then play from memory; sees clues and lengths, never answers |
| `learner.py` | solve rates per clue route and fan, the mix planner, and the LLM-edited rulebook |
| `run.py` | the 5 rounds, the final run, and the untrained-vs-trained comparison |

Tests: `python -m tests.test_all`, `python -m tests.test_pipeline`, `python -m tests.sim`
