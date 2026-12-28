# Standalone events receiver

This worker accepts the original first-screen event schema. It is not deployed
by the one-shot package. The retargeting CLI and its viewer do not use it.
The worker and its tests are retained as a separate utility.

The receiver checks the allowed origin and uses finite sets for the page,
event names and verdicts. It writes the event name, session, optional task
outcome and quantitative fields to Workers Analytics Engine. The exact
accepted fields are in [worker.js](worker.js).

Run the isolated receiver checks from the repository root with Node on
`PATH` and `python -m pytest -q CyberAgent/tests/test_events.py`. The tests
use a local stub for analytics and do not deploy a service.
