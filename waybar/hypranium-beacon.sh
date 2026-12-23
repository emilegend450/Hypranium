#!/bin/bash
# Waybar custom module for hypranium: invisible when idle, indicator while an
# agent has hands on the desktop. Click = kill switch.
#
# The module JSON is built by jq FROM the state file, never by shell string
# interpolation: last_action derives from tool arguments an agent chose, and
# hand-built JSON around it would let a crafted argument blank the indicator.
STATE="${XDG_RUNTIME_DIR:-/tmp}/hypranium/beacon.json"

if [ -f "$STATE" ]; then
    # every pid the beacon names: several servers share one beacon, and the
    # one in `pid` may be gone while another still runs
    alive=
    for pid in $(jq -r '(.pid // empty), (.pids[]? // empty)' "$STATE" 2>/dev/null); do
        if kill -0 "$pid" 2>/dev/null; then alive=1; break; fi
    done
    if [ -n "$alive" ]; then
        jq -c '{text: "󰚩", class: "active",
                tooltip: ((["agent has hands on this desktop, click to kill"]
                           + (if (.last_action // "") == "" then []
                              else ["last: " + (.last_action | tostring)] end))
                          | join("\n"))}' "$STATE" 2>/dev/null && exit 0
        # unreadable state with a live pid: still show the indicator
        printf '{"text":"󰚩","class":"active","tooltip":"agent has hands on this desktop, click to kill"}\n'
        exit 0
    fi
fi
printf '{"text":"","class":"idle","tooltip":""}\n'
