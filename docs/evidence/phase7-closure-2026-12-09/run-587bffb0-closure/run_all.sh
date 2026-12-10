#!/bin/bash
cd /c/Users/thato/Downloads/Johanna
export JOHANNA_BROWSER_FAILURE_DIR=C:/Users/thato/AppData/Local/Temp/claude/s/441059676181/scratchpad/runs/closure/browser-failures
for i in 1 2 3; do
  for v in 313 311; do
    if [ $v = 313 ]; then PY=.venv/Scripts/python.exe; else PY=.venv311/Scripts/python.exe; fi
    export JOHANNA_BROWSER_RUN_ID=closure-$v-run$i
    $PY -m pytest -p no:cacheprovider -q -rfEs > C:/Users/thato/AppData/Local/Temp/claude/s/441059676181/scratchpad/runs/closure/$JOHANNA_BROWSER_RUN_ID.txt 2>&1
    echo "exit=$?" >> C:/Users/thato/AppData/Local/Temp/claude/s/441059676181/scratchpad/runs/closure/$JOHANNA_BROWSER_RUN_ID.txt
    tail -3 C:/Users/thato/AppData/Local/Temp/claude/s/441059676181/scratchpad/runs/closure/$JOHANNA_BROWSER_RUN_ID.txt > C:/Users/thato/AppData/Local/Temp/claude/s/441059676181/scratchpad/runs/closure/$JOHANNA_BROWSER_RUN_ID.summary
  done
done
