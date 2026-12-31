# AGENTS.md

## Architecture
- `src/` (React) reaches `otoutsushi/` (Python) only through the worker protocol: `src/bridge.ts` → `src-tauri/src/main.rs` in the app, `src/localWorker.ts` in the dev server → `otoutsushi/worker.py`
- `otoutsushi/` imports stay acyclic, and the model modules never import `engine`: `tests/test_architecture.py`
- `ios/OtoutsushiKit/` uses Foundation only, and the iOS app neither logs nor reaches the network: `tests/test_repo_rules.py`
- `otoutsushi/text.py` has a Swift port, `ios/OtoutsushiKit/Sources/OtoutsushiKit/TextExport.swift`. Change both, then run `.venv/bin/python ios/scripts/generate_fixtures.py`
- `otoutsushi/vendor/` is third-party code kept as published
- Change only what the task needs. Unrelated edits go in their own pull request

## Coding
- Before the first tool call on a coding request, load the coding-* skill whose description matches it
- New behaviour comes with a test for it
- No test is deleted, skipped or loosened without a person agreeing
- A type error or lint warning is fixed, never silenced
- No new comment in code, except a cited outside constraint (ticket, spec, upstream issue), a directive a tool reads, a licence or provenance header, or a test's oracle identifier
- No `TODO`, `FIXME` or `#TODO(agent):` note and no hedge ("probably", "for now", "fix later") in code or docs. Unfinished work is reported, not written down
- A page outside the code is an index (paths, symbols, commands). `README.md`, `ios/README.md` and `THIRD_PARTY_NOTICES.md` are published to users and are updated with the behaviour they describe
- The screen calls a song 曲, text fields let an input method's Enter and Escape through, and colours come from tokens: `src/repoRules.test.ts`

## Verification
- Install: `README.md` § 開発環境. Browser tests also need `make models` and `npx playwright install chromium`
- After every change: `./scripts/verify.sh`. Before a pull request: `./scripts/verify.sh --full`
- `audit`, `ios-core` and `e2e` need the npm registry, SwiftPM's own sandbox and port 1420: run them outside an agent's command sandbox
- One area only: add `python`, `frontend`, `browser`, `native` or `ios`
- A change to `src/` or `otoutsushi/worker.py` also runs its browser spec from `docs/feature-map.md`
- A failing check is investigated and repaired. Logs: `.verify/logs/`, times: `.verify/timings`, browser screenshots: `test-results/`
- To find a feature's code and tests: `docs/feature-map.md`

## Safety
- Production is never changed directly
- No secret or credential is printed, committed or pasted into a file
- These need a person before the change is made: a new or upgraded dependency, the saved project format (`otoutsushi/model.py`, `otoutsushi/storage.py`), model weights and their hashes, and anything else `.github/CODEOWNERS` lists

## Pull requests
- Fill every section of the template, with the verification output
- Say what was not verified and what could go wrong
- A pull request with a failing required check is not merged

## Discipline — nothing checks these
- Unrelated edits kept out of a change
- The matching skill loaded first
- A test for new behaviour, and no test deleted, skipped or loosened
- No suppression of a type error or lint warning
- The comment ban, beyond the notes, hedges and commented-out Python the checks see
- An index page that restates the code
- Production and secrets
