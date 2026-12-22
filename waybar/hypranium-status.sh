#!/bin/bash
# Waybar custom module for Hypranium's activity indicator: hidden when idle,
# a dot and ULTRA while an agent has hands on the live desktop.
#
# The module JSON is built by jq FROM the state file, never by shell string
# interpolation: `tool` is a name an agent chose, and hand-built JSON around
# it would let a crafted value forge or blank the indicator.
STATE="${XDG_RUNTIME_DIR:-/tmp}/hypranium/state.json"

if [ -f "$STATE" ]; then
    # an unclean exit leaves its last state behind: only a live server's pid
    # may show, so the bar falls back to hidden instead of sticking on
    # "controlling"
    pid=$(jq -r '.pid // empty' "$STATE" 2>/dev/null)
    if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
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
fi
printf '{"text":"","class":"idle","tooltip":""}\n'
