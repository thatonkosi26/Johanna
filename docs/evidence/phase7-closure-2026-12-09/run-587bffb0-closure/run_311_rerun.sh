#!/bin/bash
cd /c/Users/thato/Downloads/Johanna
D=C:/Users/thato/AppData/Local/Temp/claude/s/441059676181/scratchpad/runs/closure
export JOHANNA_BROWSER_FAILURE_DIR=$D/browser-failures
export JOHANNA_BROWSER_RUN_ID=closure-311-rerun1
.venv311/Scripts/python.exe -m pytest -p no:cacheprovider -q -rfEs > $D/closure-311-rerun1.txt 2>&1
echo "exit=$?" >> $D/closure-311-rerun1.txt
tail -3 $D/closure-311-rerun1.txt > $D/closure-311-rerun1.summary
cat $D/closure-311-rerun1.summary
