#!/usr/bin/env bash
# Kills the terminal under a running realtalk, two ways, and checks that no helper (above all the mic) is left.
cd "$(dirname "$0")/.."
for how in hangup kill; do
  H=$(mktemp -d); command tmux -L rtclose new-session -d -x 100 -y 30 "REALTALK_HOME=$H .venv/bin/realtalk --silent --muted"
  sleep 5; P=$(command tmux -L rtclose list-panes -F '#{pane_pid}'); echo "$how: before $(pgrep -f 'RealTalk/native/bin' | wc -l | tr -d ' ') helpers"
  [ $how = hangup ] && command tmux -L rtclose kill-server || { pkill -9 -f "RealTalk/.venv/bin/realtalk --silent"; sleep .2; command tmux -L rtclose kill-server 2>/dev/null; }
  sleep 3; echo "$how: after  $(pgrep -f 'RealTalk/native/bin' | wc -l | tr -d ' ') helpers, $(pgrep -f 'realtalk --silent' | wc -l | tr -d ' ') apps"
done
