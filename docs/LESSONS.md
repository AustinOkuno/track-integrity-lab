# Lessons learned

Mistakes caught by CI, tests, benchmarks or review, and the rule that prevents
them next time. Newest first. Rows marked *(SkyWatch)* were learned in
[SkyWatch](https://github.com/AustinOkuno/skywatch) and still apply here.

| Date | What went wrong | Rule going forward |
|------|-----------------|--------------------|
| 2026-12-11 | Adding round-2 faults dropped round-1 recall (position_jump 0.90, kinematic 0.83): a *positive* timestamp skew on the same track made the later teleport look older than the newest point, so the rules discarded it as a late message. | One fault per track for round-2 faults (`faults._round2` skips touched tracks), and round-2 faults use their own RNG streams; `test_round1_faults_unchanged_by_round2` pins it. When recall on an old fault type drops after adding a new one, look for interactions before blaming the detector. |
| 2026-12-11 | Porting SkyWatch's kinematic rule onto a simulator with realistic GPS noise (4 m AIS, 10 m ADS-B) gave 5-15 false alarms per clean run: "reported 8 m/s vs implied 3 m/s" over 2 s steps. Implied speed over a short step carries `sqrt(2)*sigma/dt` of noise (2.6 m/s here); SkyWatch's noise-free sim never exercised it. | Speed tolerances include a position-noise term (`KinematicConfig.noise_tol`, 4 sigma). Simulators used for evaluation must add sensor noise, or every rule is tuned on impossibly clean data. |
| 2026-12-11 | Simulator outage test failed: messages *delayed* into an outage window survive it, because the outage is applied before the delay. | Assert on what the model really guarantees (only late messages appear inside an outage), and keep the order of messiness steps documented in `sim._apply_messiness`. |
| 2026-12-10 | *(SkyWatch)* The simulator stopped landing aircraft from 75 m/s to 0 in one step and the kinematic rule correctly flagged it. | When a detector fires on clean simulated data, check the simulator's physics before loosening the rule. |
| 2026-12-10 | *(SkyWatch)* Fault injection scaled the speed of parked aircraft (0 x 3 = 0), producing labels no detector can see. | Injected faults must change the data observably; inspect every missed label before tuning a detector. |
| 2026-12-10 | *(SkyWatch)* Messy delivery made rules fire on a takeoff roll: distance/dt over a 32 s gap is an *average* speed. | Use mean of previous and current speed only on the ground; measure every rule change on both the fault benchmark and the messy replay. |
| 2026-12-10 | *(SkyWatch)* A recording ended for one source 90 s before the other, so `silent_receiver` fired on fault-free data. | A recording ends for all sources at once (`late_after_end`). Suspect the harness when a false alarm sits at the very end of a run. |
| 2026-12-10 | *(SkyWatch)* ML trained on ground truth raised 3x more false alarms on messy-but-clean feeds. | Train and calibrate ML on what production feeds it: messy, fault-free replays. |
| 2026-12-10 | *(SkyWatch)* ML precision 0.96 per *event* hid 0.77 per *alarm*. | Report both levels; group same rule + track events <= 60 s apart into one alarm. |
| 2026-12-10 | *(SkyWatch)* Concatenated seeds reused entity IDs and merged tracks into garbage steps. | Run each seed in its own simulated day and suffix entity IDs per seed before merging. |
| 2026-12-10 | *(SkyWatch)* IsolationForest saturates outside the training range: a 75x teleport scored like the noisiest clean step. | Pair it with an out-of-range term; always test that gross outliers score far above threshold. |
| 2026-12-10 | *(SkyWatch)* A 0.1 % false-alarm threshold calibrated on one fleet gave 0.1-0.5 % on others. | Calibrate on several fleets; report the measured clean false-alarm rate on unseen data with margin from a multi-seed sweep. |
| 2026-12-10 | *(SkyWatch)* The spoof-cluster check compared fakes reported 5 s apart and saw them 1 km apart. | Dead-reckon the neighbour to the current timestamp before any cross-track proximity check. |
| 2026-12-10 | *(SkyWatch)* A single altitude spike alarmed twice (spike, then recovery). | Keep a trusted reference value; a second value agreeing with the flagged one is adopted silently. |
| 2026-12-10 | *(SkyWatch)* A bearing test failed with 359.99999 vs 0. | Compare angles with `geo.heading_delta_deg`, never `==` on raw degrees. |
| 2026-12-10 | *(SkyWatch)* Two parallel agents guessed each other's API; all tests passed but the command never worked. | Put every cross-module signature in the shared base commit; test the happy path of every CLI command. |
| 2026-12-10 | *(SkyWatch)* GitHub contents API writes are blocked in the agent environment. | Use `git push`, never the contents API. |
