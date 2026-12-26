#!/bin/sh
# The JSON escaper of the prototype against the frozen vectors of freeunit-exp#70 and, on random input, against
# nxt_utf8_sanitize() + nxt_conf_json_escape() of master.  The functions are cut out of the sources.
W=$(cd "$(dirname "$0")/.." && pwd)
docker run --rm -v "$W/t:/t:ro" -v "$W/scripts:/s:ro" -v "$W/docs-in:/v:ro" fu-alog-a python3 -I /s/esctest.py
