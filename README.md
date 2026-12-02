# Meteor ground station log

METEOR-M2 LRPT passes received and decoded with SatDump. `build.py` reads `~/meteor`, writes `passes.json`, `images.json` and 1200px copies of the edited images in `images/`; `publish.sh` runs it and pushes any changes, and a launchd job runs that every 15 minutes and whenever `~/meteor` changes.
