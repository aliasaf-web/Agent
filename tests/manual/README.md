# Manual checks

These three scripts (`audit_probe.py`, `audit_probe2.py`, `audit_probe3.py`) are the probes used for the first security audit.
They are not part of the automatic tests. They must be started as root on Linux, because they run the app as a separate user named `tester` with `runuser`, and they use fixed local ports.

Run one with `AGENT_BIN=/path/to/agent python3 tests/manual/audit_probe.py`.

The automatic tests are the `*_e2e.py` files in the folder above, run by `run-tests.sh` and by GitHub.
