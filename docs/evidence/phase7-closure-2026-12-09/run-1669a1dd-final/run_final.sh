#!/bin/bash
cd /c/Users/thato/Downloads/Johanna
R=C:/Users/thato/AppData/Local/Temp/claude/s/441059676181/scratchpad/runs/final1669
export JOHANNA_BROWSER_FAILURE_DIR=$R/browser-failures
for v in 313 311; do
  if [ $v = 313 ]; then PY=.venv/Scripts/python.exe; else PY=.venv311/Scripts/python.exe; fi
  export JOHANNA_BROWSER_RUN_ID=final1669-$v
  echo "start $(date -Is)" > $R/$JOHANNA_BROWSER_RUN_ID.meta
  $PY --version >> $R/$JOHANNA_BROWSER_RUN_ID.meta 2>&1
  $PY -m pytest -p no:cacheprovider -q -rfEs --junitxml=$R/$JOHANNA_BROWSER_RUN_ID.junit.xml > $R/$JOHANNA_BROWSER_RUN_ID.txt 2>&1
  echo "exit=$?" >> $R/$JOHANNA_BROWSER_RUN_ID.txt
  echo "end $(date -Is)" >> $R/$JOHANNA_BROWSER_RUN_ID.meta
  tail -3 $R/$JOHANNA_BROWSER_RUN_ID.txt > $R/$JOHANNA_BROWSER_RUN_ID.summary
done
cd /c/Users/thato/Downloads/Johanna && find src tests scripts pyproject.toml -type f \( -name "*.py" -o -name "*.js" -o -name "*.html" -o -name "*.css" -o -name "*.json" -o -name "*.toml" \) -not -path "*/__pycache__/*" | sort | xargs sha256sum | sha256sum > $R/tree_after.txt
cat $R/*.summary $R/tree_after.txt
