#!/bin/bash
# U1 check: the generic module must not name a task, object or tool
cd ~/Dex-Supermimic/src/dex_supermimic/tasks/track
grep -n -i -E "knife|blade|tape|carton|cut|box|unbox|lid" track_mdp.py && echo "FAIL: task words in track_mdp.py" || echo "OK: no task words in track_mdp.py"
