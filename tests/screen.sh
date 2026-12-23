#!/usr/bin/env bash
# Runs the real app, silent and with the mic closed, in a private tmux and prints what is on screen.
cd "$(dirname "$0")/.."
export REALTALK_HOME=$(mktemp -d)
T() { command tmux -L rttest "$@"; }
T kill-server 2>/dev/null
T new-session -d -x "${W:-130}" -y "${H:-34}" "REALTALK_HOME=$REALTALK_HOME TERM_PROGRAM=WezTerm COLORTERM=truecolor .venv/bin/realtalk --silent --muted"
shot() { echo "=== $1"; T capture-pane -p; [ -n "$PNG" ] && T capture-pane -pe > "$PNG/$1.ansi"; }
sleep 5; shot start
T send-keys -l "Say hello in one short sentence, then say it again in Hebrew."; T send-keys Enter; sleep 9; shot reply
T send-keys C-k; sleep 1; T send-keys -l heart; sleep 1; shot palette; T send-keys Enter; sleep .5; T send-keys -l purple; T send-keys Enter; sleep 1
T send-keys C-s; sleep 1; shot settings; T send-keys Escape; sleep 1
T send-keys -l "/mu"; sleep 1; shot hint; T send-keys Escape; T send-keys C-t; T send-keys BSpace BSpace BSpace; T send-keys Escape; sleep .5
.venv/bin/realtalk status; .venv/bin/realtalk pin "deploy at 18:00"; .venv/bin/realtalk quick emoji 🔥; .venv/bin/realtalk text "What time is it?"; sleep 6
T send-keys "?"; sleep 1; shot help; T send-keys Escape; sleep .5; shot end
T send-keys C-c; sleep 2; T list-sessions 2>&1; pgrep -fl "RealTalk/native" ; .venv/bin/realtalk history 8
