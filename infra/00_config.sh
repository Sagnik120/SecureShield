# 00_config.sh  -  read by every script. Your personal values are NOT in this file:
# they live in ~/shop-ai.env (outside the repo), created by:  bash infra/00_init_env.sh
if [ -f "$HOME/shop-ai.env" ]; then
  source "$HOME/shop-ai.env"
else
  echo "Missing ~/shop-ai.env  ->  run first:  bash infra/00_init_env.sh"
  return 1 2>/dev/null || exit 1
fi
# Folder of each service's Dockerfile (from ~/shop-ai.env; AGENT_DIR="" = no separate AI service)
export WEB_DIR="${WEB_DIR-web}"
export API_DIR="${API_DIR-api}"
export AGENT_DIR="${AGENT_DIR-agent}"
export GEMINI_MODEL="${GEMINI_MODEL:-gemini-3.5-flash-lite}"
active_services() { echo web api; [ -n "${AGENT_DIR:-}" ] && echo agent; return 0; }
dir_of() { case "$1" in web) echo "$WEB_DIR";; api) echo "$API_DIR";; agent) echo "$AGENT_DIR";; esac; }

# ---- usually leave as is -----------------------------------------------------
export REGION="asia-southeast1"   # Singapore: same city as Neon's aws-ap-southeast-1
export INVOKER_FLAG="${INVOKER_FLAG:---allow-unauthenticated}"   # 03 falls back automatically if blocked
export AR_REPO="apps"                            # Artifact Registry repository (images)
export CONN="${CONN:-github-conn}"               # Cloud Build <-> GitHub connection name
export CONN_REGION="${CONN_REGION:-$REGION}"     # where that connection (and the triggers) live;
                                                 # 04 detects it if you picked another region
export WEB_SA="web-sa@${PROJECT_ID}.iam.gserviceaccount.com"
export API_SA="api-sa@${PROJECT_ID}.iam.gserviceaccount.com"
export AGENT_SA="agent-sa@${PROJECT_ID}.iam.gserviceaccount.com"
export DEPLOY_SA="deployer-sa@${PROJECT_ID}.iam.gserviceaccount.com"   # used by CI builds

# --quiet: never stop to ask "project not accessible, continue?" (it would look frozen)
gcloud config set project "$PROJECT_ID" --quiet >/dev/null 2>&1 || true
gcloud config set run/region "$REGION" --quiet >/dev/null 2>&1 || true
