# Track Integrity Lab

Detect spoofed and corrupted position data in ADS-B (aircraft) and AIS (ship)
tracks, and measure it: seeded fault injection into simulated Texas traffic,
ground-truth labels, precision / recall / false alarms per track-hour.

A standalone, deeper spin-off of the Track Integrity module in
[SkyWatch](https://github.com/AustinOkuno/skywatch). Work in progress — see
[docs/ROADMAP.md](docs/ROADMAP.md).

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev,ml]"
tilab evaluate --seeds 1-3 --messy
```

All numbers come from simulated data.
