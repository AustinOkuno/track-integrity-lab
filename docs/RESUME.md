# Track Integrity Lab on a resume

Draft bullets and interview prep. Every number comes from
[RESULTS.md](RESULTS.md) (`tilab report`) or the test suite as of this commit;
re-check them after re-running the report. The data is simulated: say so.

## Resume entry

**Track Integrity Lab: spoofing and data-fault detection for aircraft and ship tracks**
*Python, pydantic, scikit-learn, statistics (bootstrap CIs), GitHub Actions, HTML Canvas*
github.com/AustinOkuno/track-integrity-lab · live demo on GitHub Pages

Pick 3-4:

- Built streaming detectors for spoofed ADS-B/AIS tracks, including a
  dead-reckoning drift monitor that catches GNSS pull-off attacks staying inside
  physical limits (100 % of drifts ≥ 5 m/s, median 35 s), plus replay, clock-skew
  and identity-swap detectors.
- Designed a reproducible benchmark: a seeded Texas air/sea traffic simulator
  with GPS noise and messy delivery, 10 fault types with ground-truth labels, and
  bootstrap 95 % confidence intervals. Across 350 injected faults (~200 simulated
  track-hours): 98.9 % recall, 99.6 % precision per alarm, 0.01 false alarms per
  track-hour.
- Showed with ablation and a detector × fault matrix that the physics-based
  detectors beat an IsolationForest baseline: the ML model added almost no recall
  and 40x the false alarms (0.43 vs 0.01 per track-hour).
- Found and fixed 7 bugs in the simulator, fault injector and detectors (heading lag that mimicked GNSS
  drift, fault types masking each other, unobservable labels) by inspecting every
  miss and false alarm; documented each with a prevention rule.
- Shipped a dependency-free interactive demo (Canvas map, timeline scrubber,
  true/false positive and missed-fault overlays) deployed by GitHub Actions.

## Interview prep: questions you should be able to answer

**Why sum residuals instead of thresholding each step?** A 3 m/s drift adds
15 m per 5 s step, below the ~14 m per-step noise. Summed over 120 s the drift
is 360 m while the position noise telescopes to ~√2·10 m. Velocity noise does
accumulate (random walk), which the closed-form sigma includes.

**Why not a Kalman filter?** Same idea (innovation test); the window sum is
easier to explain and its noise has a closed form, so the threshold is in
sigmas. A KF would add process-noise tuning for manoeuvres.

**How do you know the numbers aren't overfit?** Thresholds come from the noise
model, not from fitting the benchmark; clean days must produce 0 alarms (a
test); the ML baseline is trained on disjoint seeds. Honest caveat: the
simulator and the detectors share assumptions (e.g. heading = course), so real
data would be lower.

**Why bootstrap over days, not events?** Events in one day are correlated (one
bad track raises several), so the day is the independent unit.

**Why is ML only a baseline?** The ablation: removing it loses 3 of 350
detections; adding it costs 0.42 false alarms per track-hour. An operator
would turn it off.

**What would break on real data?** Real AIS heading is a gyro reading, not
course over ground (use COG when available); replay attackers can add noise
(needs statistical, not exact, matching); multiple receivers would allow
cross-receiver consistency checks.
