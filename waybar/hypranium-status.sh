#!/bin/bash
# Waybar custom module for Hypranium's activity indicator: hidden when idle,
# a dot and ULTRA while an agent has hands on the live desktop.
#
# The module JSON is built by jq FROM the state file, never by shell string
# interpolation: `tool` is a name an agent chose, and hand-built JSON around
# it would let a crafted value forge or blank the indicator.
STATE="${XDG_RUNTIME_DIR:-/tmp}/hypranium/state.json"

if [ -f "$STATE" ]; then
    out=$(jq -c '
        select(.state != null and .state != "idle")
        | {text: "● ULTRA",
           class: (.state | tostring),
           tooltip: ("Hypranium " + (.state | tostring)
                     + (if (.tool // "") == "" then "" else ": " + (.tool | tostring) end))}
    ' "$STATE" 2>/dev/null)
    if [ -n "$out" ]; then
        printf '%s\n' "$out"
        exit 0
    fi
fi
printf '{"text":"","class":"idle","tooltip":""}\n'
