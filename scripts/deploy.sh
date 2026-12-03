#!/bin/bash
set -uo pipefail
cd /media/Sruti/iamthat/work/sales/nidhipati
if [ -n "$(git status --porcelain)" ]; then
  echo "дерево грязное: закоммить правки — иначе /health покажет старый HEAD при новом коде" >&2
  exit 2
fi
WANT=$(git rev-parse --short HEAD)
systemctl --user restart nidhipati-mcp.service >/dev/null 2>&1 || true
for _ in $(seq 1 8); do
  sleep 1
  GOT=$(curl -s -m 3 http://127.0.0.1:8291/health | python3 -c 'import json,sys; print(json.load(sys.stdin).get("commit",""))' 2>/dev/null)
  [ "$GOT" = "$WANT" ] && { echo "deploy ok: $WANT"; exit 0; }
done
echo "deploy FAILED: head $WANT, работает ${GOT:-нет ответа}" >&2; exit 1
