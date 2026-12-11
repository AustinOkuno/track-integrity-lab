# CLAUDE.md — working agreement for agents in this repo

Read this file and `docs/LESSONS.md` before starting any change. Add a row to
`docs/LESSONS.md` whenever CI, a review, a benchmark or a test catches a mistake.

## Project
Track Integrity Lab: detect spoofed and corrupted position data in ADS-B
(aircraft) and AIS (ship) tracks, and *prove* it with seeded fault injection and
measured precision/recall. A standalone, deeper spin-off of the Track Integrity
module in [SkyWatch](https://github.com/AustinOkuno/skywatch).

## Layout
- `tilab/model.py`, `tilab/geo.py` — normalized `Observation`, spherical geometry
- `tilab/sim.py` — deterministic Texas air/sea traffic with noise and messy delivery
- `tilab/faults.py` — seeded fault injection with ground-truth labels
- `tilab/detectors/` — streaming detectors (`base.py` = the `Detector` contract)
- `tilab/eval/` — scoring (event and alarm level), benchmarks, reports
- `tilab/cli.py` — `tilab evaluate | benchmark | report | export-demo`
- `tilab/export.py` — demo payload for `site/`
- `site/` — static demo page (GitHub Pages)
- `docs/` — lessons, threat model / roadmap, results

## Commands
- `python -m venv .venv && . .venv/bin/activate && pip install -e ".[dev,ml]"`
- `ruff check . && ruff format --check . && mypy tilab tests && pytest --cov=tilab`
- Coverage gate: `[tool.coverage.report] fail_under` in `pyproject.toml`
  (measured total minus ~2 points; re-measure before moving it).
- `tilab evaluate --seeds 1-5 --messy` prints the scoring table.
- `tilab report` regenerates docs/RESULTS.md + site/data/results.json (~25 s);
  `tilab export-demo` regenerates site/data/demo.json (a test fails if it is
  stale; RESULTS.md is not checked, so regenerate it yourself). Re-run both after changing sim, faults or detectors.
- Demo check: `python -m http.server -d site`, screenshot with Playwright, no
  console errors, no overflow.

## Conventions
- Everything is a pure function of its inputs: no I/O in detectors, no wall clock
  (pass `now` in), one `random.Random(f"{seed}:{component}")` per component.
- Timestamps are timezone-aware UTC. Units: metres, m/s, degrees.
- Detectors implement `tilab.detectors.base.Detector` (`name`, `process`, `tick`)
  and register in `tilab.detectors.default_detectors()`. Thresholds live in a
  frozen pydantic config with `extra="forbid"`.
- Every fault type lives in `tilab.faults.FAULT_TYPES`, produces `FaultLabel`s,
  and must change the data *observably* (see LESSONS).
- A new detector must report 0 false alarms on clean simulated traffic
  (`tests/test_sim.py`) unless the README says otherwise with a number.
- Headline numbers in the README come from a command in `docs/RESULTS.md`,
  never typed by hand. Say "simulated data" wherever they appear.
- No resume or job-search material in the repo (it is public); keep it in the
  project's private files.
- mypy is strict for package and tests; keep it green.

## PR workflow
- One milestone per PR, small and reviewable. Description: what + **why**, short,
  so Austin can defend every design choice in an interview.
- Branch `claude/project-thread-xjd0y1`; squash-merge once CI is green, then
  reset the branch to the new `main`.

## Parallel agent workflow
- Split work only along module boundaries already defined in a committed base
  (`Detector` protocol, `FAULT_TYPES`, `FaultLabel`, `IntegrityEvent`).
- Each agent gets its own git worktree and its own venv; nobody shares an
  editable install. Agents commit locally; the lead integrates one PR at a time.
- After integrating, run the full suite, `tilab evaluate` and the demo export on
  the integrated tree, and read the end-to-end flow before calling it done.
