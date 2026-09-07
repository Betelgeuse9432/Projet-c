#!/usr/bin/env bash
set -Eeuo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd -- "$SCRIPT_DIR/../.." && pwd)"
cd "$ROOT"

CONFIG="$ROOT/config/campaign_controller.local.json"
VENV="$ROOT/.venv"
TIMEOUT="120"

usage() {
  cat <<'EOF'
Usage: bash ops/booster/acceptance_test.sh [--timeout N]

Test destructif réservé à une campagne smoke créée avec bootstrap.sh --test.
Il tue volontairement le contrôleur, vérifie la reprise systemd, puis arrête
proprement la campagne et vérifie les hashes.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --timeout) TIMEOUT="$2"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Option inconnue: $1" >&2; usage >&2; exit 2 ;;
  esac
done

if [[ "$(uname -s)" != "Linux" ]]; then
  echo "Ce test d'acceptation nécessite Linux/systemd." >&2
  exit 2
fi
if [[ ! -x "$VENV/bin/project-c-campaign" ]]; then
  echo "Venv/Projet C non installé. Lance d'abord bootstrap.sh --test." >&2
  exit 2
fi
if [[ ! -f "$CONFIG" ]]; then
  echo "Configuration locale absente. Lance d'abord bootstrap.sh --test." >&2
  exit 2
fi
if ! command -v systemctl >/dev/null 2>&1; then
  echo "systemctl absent." >&2
  exit 2
fi

# Barrière de sécurité: le test doit viser explicitement le worker smoke versionné.
"$VENV/bin/python" - "$CONFIG" <<'PY'
import json
import sys

with open(sys.argv[1], encoding="utf-8") as handle:
    raw = json.load(handle)
command = raw.get("command") or []
if not any(str(part).replace("\\", "/").endswith("tools/campaign_smoke_worker.py") for part in command):
    raise SystemExit(
        "REFUS: le test destructif n'est autorisé que si la commande utilise "
        "tools/campaign_smoke_worker.py"
    )
PY

read_state() {
  "$VENV/bin/project-c-campaign" status --config "$CONFIG"
}

state_field() {
  local field="$1"
  read_state | "$VENV/bin/python" -c "import json,sys; print(json.load(sys.stdin).get('$field', ''))"
}

wait_for_python() {
  local description="$1"
  local expression="$2"
  local start now
  start="$(date +%s)"
  while true; do
    if read_state | "$VENV/bin/python" -c "import json,sys; s=json.load(sys.stdin); raise SystemExit(0 if ($expression) else 1)" 2>/dev/null; then
      return 0
    fi
    now="$(date +%s)"
    if (( now - start >= TIMEOUT )); then
      echo "Timeout: $description" >&2
      read_state >&2 || true
      return 1
    fi
    sleep 1
  done
}

assert_service_active() {
  local unit="$1"
  if ! systemctl is-active --quiet "$unit"; then
    echo "Service inactif: $unit" >&2
    systemctl --no-pager --full status "$unit" >&2 || true
    exit 1
  fi
}

echo "[1/7] Vérification des services"
assert_service_active project-c-campaign.service
assert_service_active project-c-watchdog.service

STATE="$(state_field state)"
if [[ "$STATE" != "RUNNING" ]]; then
  echo "Campagne non RUNNING avant test: $STATE" >&2
  exit 1
fi

CAMPAIGN_ID="$(state_field campaign_id)"
echo "Campagne smoke confirmée: $CAMPAIGN_ID"

echo "[2/7] Vérification que la campagne produit réellement des runs"
BEFORE="$(state_field completed_runs)"
BEFORE="${BEFORE:-0}"
wait_for_python "aucun nouveau run terminé" "int(s.get('completed_runs') or 0) > int('$BEFORE')"
AFTER="$(state_field completed_runs)"
echo "Runs terminés: $BEFORE -> $AFTER"

echo "[3/7] Injection d'un crash brutal du contrôleur"
OLD_PID="$(state_field controller_pid)"
if [[ -z "$OLD_PID" || "$OLD_PID" == "None" ]]; then
  echo "PID contrôleur absent." >&2
  exit 1
fi
kill -9 "$OLD_PID"
echo "Contrôleur PID $OLD_PID tué volontairement."

echo "[4/7] Vérification du redémarrage automatique et de la reprise"
START="$(date +%s)"
NEW_PID=""
while true; do
  NEW_PID="$(state_field controller_pid 2>/dev/null || true)"
  STATE="$(state_field state 2>/dev/null || true)"
  if [[ -n "$NEW_PID" && "$NEW_PID" != "$OLD_PID" && "$STATE" == "RUNNING" ]]; then
    break
  fi
  NOW="$(date +%s)"
  if (( NOW - START >= TIMEOUT )); then
    echo "Le contrôleur n'a pas repris après crash." >&2
    systemctl --no-pager --full status project-c-campaign.service >&2 || true
    exit 1
  fi
  sleep 1
done
assert_service_active project-c-campaign.service
assert_service_active project-c-watchdog.service
echo "Reprise confirmée: PID $OLD_PID -> $NEW_PID"

# Laisser au watchdog au moins deux cycles de polling pour envoyer l'alerte crash.
sleep 5

echo "[5/7] Vérification que la campagne continue après reprise"
RECOVERY_BEFORE="$(state_field completed_runs)"
RECOVERY_BEFORE="${RECOVERY_BEFORE:-0}"
wait_for_python "aucun run terminé après reprise" "int(s.get('completed_runs') or 0) > int('$RECOVERY_BEFORE')"

echo "[6/7] Arrêt propre et drainage"
"$VENV/bin/project-c-campaign" stop --config "$CONFIG" >/dev/null
wait_for_python "la campagne n'a pas atteint READY" "str(s.get('state')) == 'READY' and int(s.get('active_runs') or 0) == 0"

# Le service doit sortir proprement et ne pas être relancé par Restart=on-failure.
for _ in $(seq 1 15); do
  if ! systemctl is-active --quiet project-c-campaign.service; then
    break
  fi
  sleep 1
done
if systemctl is-active --quiet project-c-campaign.service; then
  echo "Le service campagne est toujours actif après READY." >&2
  exit 1
fi

echo "[7/7] Vérification cryptographique des résultats"
"$VENV/bin/project-c-campaign" verify --config "$CONFIG"

"$VENV/bin/python" - "$CONFIG" <<'PY' || true
import sys
from campaign_controller.core import CampaignConfig, load_status
from campaign_controller.local_runtime import load_local_runtime
from campaign_controller.notifications import send_message

config_path = sys.argv[1]
load_local_runtime(config_path)
config = CampaignConfig.from_file(config_path)
state = load_status(config)
text = "\n".join([
    "✅ Projet C — test d'acceptation réussi",
    "",
    f"Campagne : {config.campaign_id}",
    f"Runs terminés : {state.get('completed_runs')}",
    "Crash brutal détecté, reprise systemd validée, arrêt propre et hashes validés.",
])
send_message(config_path, text, require_enabled=True)
PY

echo
echo "============================================"
echo "TEST D'ACCEPTATION DISTANT: OK"
echo "============================================"
echo "La campagne smoke est maintenant arrêtée proprement (READY)."
echo "Vérifie aussi que Telegram a reçu l'alerte watchdog lors du kill -9."
