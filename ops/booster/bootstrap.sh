#!/usr/bin/env bash
set -Eeuo pipefail

BRANCH_REQUIRED="infra/campaign-watchdog-telegram-v1"
MODE="production"
TEMPLATE="config/campaign_controller.example.json"
CAMPAIGN_ID=""
RECONFIGURE=0
NO_SYSTEMD=0
WAIT_SECONDS="1800"

usage() {
  cat <<'EOF'
Usage: bash ops/booster/bootstrap.sh [options]

Options:
  --test                 test bout-en-bout; dead-man externe facultatif; charge définie par --template
  --production           mode par défaut; exige un dead-man externe
  --template PATH        JSON modèle de campagne (défaut: config/campaign_controller.example.json)
  --campaign-id ID       identifiant explicite; sinon généré automatiquement
  --reconfigure          recrée les fichiers *.local.json
  --no-systemd           prépare et valide sans installer/démarrer les services
  --wait-seconds N       attente max du passage CALIBRATING -> RUNNING (défaut: 1800)
  -h, --help             afficher cette aide

Secrets acceptés aussi via l'environnement, ce qui permet un bootstrap non interactif:
  PROJECT_C_TELEGRAM_BOT_TOKEN
  PROJECT_C_TELEGRAM_CHAT_ID
  PROJECT_C_DEADMAN_URL
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --test) MODE="test"; shift ;;
    --production) MODE="production"; shift ;;
    --template) TEMPLATE="$2"; shift 2 ;;
    --campaign-id) CAMPAIGN_ID="$2"; shift 2 ;;
    --reconfigure) RECONFIGURE=1; shift ;;
    --no-systemd) NO_SYSTEMD=1; shift ;;
    --wait-seconds) WAIT_SECONDS="$2"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Option inconnue: $1" >&2; usage >&2; exit 2 ;;
  esac
done

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd -- "$SCRIPT_DIR/../.." && pwd)"
cd "$ROOT"

if [[ "$(uname -s)" != "Linux" ]]; then
  echo "Le boosteur serveur nécessite Linux; utilise les commandes Python directement pour un test local." >&2
  exit 2
fi

if command -v git >/dev/null 2>&1; then
  CURRENT_BRANCH="$(git branch --show-current 2>/dev/null || true)"
  if [[ -n "$CURRENT_BRANCH" && "$CURRENT_BRANCH" != "$BRANCH_REQUIRED" ]]; then
    echo "Branche incorrecte: $CURRENT_BRANCH" >&2
    echo "Le boosteur doit être lancé depuis $BRANCH_REQUIRED" >&2
    exit 2
  fi
fi

if [[ "$TEMPLATE" = /* ]]; then
  TEMPLATE_PATH="$TEMPLATE"
else
  TEMPLATE_PATH="$ROOT/$TEMPLATE"
fi
if [[ ! -f "$TEMPLATE_PATH" ]]; then
  echo "Template de campagne introuvable: $TEMPLATE_PATH" >&2
  exit 2
fi

if [[ "$EUID" -eq 0 ]]; then
  SUDO=""
  RUN_USER="${SUDO_USER:-root}"
else
  RUN_USER="$(id -un)"
  if command -v sudo >/dev/null 2>&1; then
    SUDO="sudo"
  else
    SUDO=""
  fi
fi

python_ok() {
  "$1" - <<'PY' >/dev/null 2>&1
import sys
raise SystemExit(0 if sys.version_info >= (3, 11) else 1)
PY
}

PYTHON=""
for candidate in python3 python3.13 python3.12 python3.11; do
  if command -v "$candidate" >/dev/null 2>&1 && python_ok "$candidate"; then
    PYTHON="$(command -v "$candidate")"
    break
  fi
done

if [[ -z "$PYTHON" ]] || ! "$PYTHON" -m venv --help >/dev/null 2>&1; then
  if command -v apt-get >/dev/null 2>&1 && { [[ "$EUID" -eq 0 ]] || [[ -n "$SUDO" ]]; }; then
    echo "Installation des prérequis système..."
    $SUDO apt-get update
    $SUDO apt-get install -y python3 python3-venv python3-pip git curl ca-certificates
    PYTHON="$(command -v python3)"
    if ! python_ok "$PYTHON"; then
      $SUDO apt-get install -y python3.11 python3.11-venv || true
      if command -v python3.11 >/dev/null 2>&1 && python_ok python3.11; then
        PYTHON="$(command -v python3.11)"
      fi
    fi
  fi
fi

if [[ -z "$PYTHON" ]] || ! python_ok "$PYTHON"; then
  echo "Python >= 3.11 est requis et n'a pas pu être installé automatiquement." >&2
  exit 2
fi

if ! "$PYTHON" -m venv --help >/dev/null 2>&1; then
  echo "Le module venv est absent pour $PYTHON." >&2
  exit 2
fi

VENV="$ROOT/.venv"
if [[ ! -x "$VENV/bin/python" ]]; then
  echo "Création du venv: $VENV"
  "$PYTHON" -m venv "$VENV"
fi

"$VENV/bin/python" -m pip install --upgrade pip setuptools wheel
"$VENV/bin/python" -m pip install -e "$ROOT"

LOCAL_CONFIG="$ROOT/config/campaign_controller.local.json"
RUNTIME_CONFIG="$ROOT/config/runtime.local.json"

# Réécrire la configuration pendant qu'une campagne tourne créerait deux réalités concurrentes :
# le contrôleur garderait l'ancienne config en mémoire alors que watchdog/CLI liraient la nouvelle.
# Surtout, le boosteur ne doit jamais usurper l'autorité d'arrêt manuel de l'utilisateur.
if [[ "$RECONFIGURE" -eq 1 ]] && command -v systemctl >/dev/null 2>&1; then
  if systemctl is-active --quiet project-c-campaign.service 2>/dev/null; then
    echo "Reconfiguration refusée: project-c-campaign.service est encore actif." >&2
    echo "Arrête d'abord proprement la campagne avec project-c-campaign stop, puis relance le boosteur." >&2
    exit 2
  fi
fi

BOOST_ARGS=(
  --template "$TEMPLATE_PATH"
  --campaign-config "$LOCAL_CONFIG"
  --runtime-config "$RUNTIME_CONFIG"
)
if [[ -n "$CAMPAIGN_ID" ]]; then
  BOOST_ARGS+=(--campaign-id "$CAMPAIGN_ID")
fi
if [[ "$RECONFIGURE" -eq 1 ]]; then
  BOOST_ARGS+=(--reconfigure)
fi
if [[ "$MODE" == "test" ]]; then
  BOOST_ARGS+=(--allow-no-deadman)
fi

"$VENV/bin/project-c-booster" "${BOOST_ARGS[@]}"

# Si le boosteur a été lancé avec sudo, les secrets 0600 doivent appartenir
# à l'utilisateur qui exécutera les services, pas à root.
if [[ "$EUID" -eq 0 && "$RUN_USER" != "root" ]]; then
  RUN_GROUP="$(id -gn "$RUN_USER")"
  chown "$RUN_USER:$RUN_GROUP" "$LOCAL_CONFIG" "$RUNTIME_CONFIG"
fi

if [[ "$MODE" == "production" ]]; then
  "$VENV/bin/python" - "$LOCAL_CONFIG" "$RUNTIME_CONFIG" <<'PY'
import json
import sys

campaign_path, runtime_path = sys.argv[1:3]
with open(campaign_path, encoding="utf-8") as handle:
    campaign = json.load(handle)
with open(runtime_path, encoding="utf-8") as handle:
    runtime = json.load(handle)
deadman = campaign.get("deadman") or {}
environment = runtime.get("environment") or {}
url_env = str(deadman.get("url_env", "PROJECT_C_DEADMAN_URL"))
if not deadman.get("enabled") or not str(environment.get(url_env, "")).strip():
    raise SystemExit(
        "Mode production refusé: dead-man externe absent. "
        "Relance avec --reconfigure et fournis PROJECT_C_DEADMAN_URL."
    )
PY
fi

"$VENV/bin/project-c-campaign" doctor --config "$LOCAL_CONFIG"

if [[ "$NO_SYSTEMD" -eq 1 ]]; then
  echo
  echo "Préparation terminée sans systemd."
  echo "Lancement manuel:"
  echo "  $VENV/bin/project-c-campaign watchdog --config $LOCAL_CONFIG"
  echo "  $VENV/bin/project-c-campaign start --config $LOCAL_CONFIG"
  exit 0
fi

if ! command -v systemctl >/dev/null 2>&1; then
  echo "systemd/systemctl absent; relance avec --no-systemd ou utilise une distribution compatible." >&2
  exit 2
fi
if [[ "$EUID" -ne 0 && -z "$SUDO" ]]; then
  echo "sudo est requis pour installer les services systemd." >&2
  exit 2
fi

UNIT_DIR="/etc/systemd/system"

$SUDO tee "$UNIT_DIR/project-c-campaign.service" >/dev/null <<EOF
[Unit]
Description=Projet C remote causal campaign
Wants=network-online.target
After=network-online.target
StartLimitIntervalSec=300
StartLimitBurst=3

[Service]
Type=simple
User=$RUN_USER
WorkingDirectory=$ROOT
Environment=PYTHONUNBUFFERED=1
ExecStart="$VENV/bin/project-c-campaign" start --config "$LOCAL_CONFIG"
Restart=on-failure
RestartSec=10
TimeoutStopSec=30

[Install]
WantedBy=multi-user.target
EOF

$SUDO tee "$UNIT_DIR/project-c-watchdog.service" >/dev/null <<EOF
[Unit]
Description=Projet C independent campaign watchdog
Wants=network-online.target
After=network-online.target project-c-campaign.service

[Service]
Type=simple
User=$RUN_USER
WorkingDirectory=$ROOT
Environment=PYTHONUNBUFFERED=1
ExecStart="$VENV/bin/project-c-campaign" watchdog --config "$LOCAL_CONFIG"
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

HEARTBEAT_INTERVAL="$($VENV/bin/python - "$LOCAL_CONFIG" <<'PY'
import json, sys
raw=json.load(open(sys.argv[1], encoding='utf-8'))
print(max(10, int((raw.get('deadman') or {}).get('interval_seconds', 60))))
PY
)"

$SUDO tee "$UNIT_DIR/project-c-heartbeat.service" >/dev/null <<EOF
[Unit]
Description=Projet C external dead-man heartbeat
Wants=network-online.target
After=network-online.target

[Service]
Type=oneshot
User=$RUN_USER
WorkingDirectory=$ROOT
ExecStart="$VENV/bin/project-c-heartbeat" --config "$LOCAL_CONFIG"
EOF

$SUDO tee "$UNIT_DIR/project-c-heartbeat.timer" >/dev/null <<EOF
[Unit]
Description=Projet C periodic dead-man heartbeat

[Timer]
OnBootSec=20s
OnUnitActiveSec=${HEARTBEAT_INTERVAL}s
AccuracySec=5s
Persistent=true
Unit=project-c-heartbeat.service

[Install]
WantedBy=timers.target
EOF

$SUDO systemctl daemon-reload
$SUDO systemctl enable project-c-watchdog.service
$SUDO systemctl enable project-c-heartbeat.timer
$SUDO systemctl enable project-c-campaign.service

# Watchdog garde CampaignConfig en mémoire et le timer garde son intervalle actif. Un simple
# enable --now ne recharge donc pas une nouvelle campagne. On redémarre uniquement ces deux
# services auxiliaires; la campagne elle-même n'est jamais stoppée automatiquement ici.
$SUDO systemctl restart project-c-watchdog.service
$SUDO systemctl restart project-c-heartbeat.timer
$SUDO systemctl start project-c-campaign.service

state_value() {
  "$VENV/bin/project-c-campaign" status --config "$LOCAL_CONFIG" 2>/dev/null | \
    "$VENV/bin/python" -c 'import json,sys; print(json.load(sys.stdin).get("state", "UNKNOWN"))' 2>/dev/null || true
}

STARTED_AT="$(date +%s)"
LAST_STATE=""
while true; do
  STATE="$(state_value)"
  if [[ "$STATE" != "$LAST_STATE" && -n "$STATE" ]]; then
    echo "État campagne: $STATE"
    LAST_STATE="$STATE"
  fi
  case "$STATE" in
    RUNNING) break ;;
    FAILED)
      echo "La campagne a atteint FAILED pendant le bootstrap." >&2
      $SUDO systemctl --no-pager --full status project-c-campaign.service || true
      exit 2
      ;;
  esac
  NOW="$(date +%s)"
  if (( NOW - STARTED_AT >= WAIT_SECONDS )); then
    echo "Le service continue en arrière-plan, mais le benchmark n'a pas atteint RUNNING avant ${WAIT_SECONDS}s." >&2
    break
  fi
  sleep 2
done

if [[ "$(state_value)" == "RUNNING" ]]; then
  "$VENV/bin/python" - "$LOCAL_CONFIG" <<'PY' || true
import json
import sys
from campaign_controller.core import CampaignConfig, CampaignPaths
from campaign_controller.local_runtime import load_local_runtime
from campaign_controller.notifications import send_message

config_path = sys.argv[1]
load_local_runtime(config_path)
config = CampaignConfig.from_file(config_path)
paths = CampaignPaths.from_config(config)
state = json.loads(paths.state.read_text(encoding="utf-8"))
calibration = {}
if paths.calibration_report.exists():
    calibration = json.loads(paths.calibration_report.read_text(encoding="utf-8"))
workers = state.get("workers") or calibration.get("selected_workers")
samples = calibration.get("samples") or []
lines = [
    "🚀 Projet C — boosteur opérationnel",
    "",
    f"Campagne : {config.campaign_id}",
    f"Workers retenus : {workers}",
    f"Niveaux benchmarkés : {len(samples)}",
    "Campagne et watchdog tournent sous systemd.",
]
send_message(config_path, "\n".join(lines), require_enabled=True)
PY
fi

echo
echo "Boosteur terminé. Les services sont indépendants de la session SSH."
echo "Campagne : project-c-campaign.service"
echo "Watchdog : project-c-watchdog.service"
echo "Heartbeat: project-c-heartbeat.timer"
echo
echo "État:"
"$VENV/bin/project-c-campaign" status --config "$LOCAL_CONFIG" || true
