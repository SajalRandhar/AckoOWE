#!/bin/sh
# Double-click to start OWE Journey Resolution. Close this window (or press Ctrl+C) to stop it.
cd "$(dirname "$0")"
echo "Starting OWE on http://127.0.0.1:8776 ..."
( sleep 3; open "http://127.0.0.1:8776" ) >/dev/null 2>&1 &
exec ./run-demo 8776
