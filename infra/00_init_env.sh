# 00_init_env.sh  -  saves YOUR values in ~/shop-ai.env (Cloud Shell home, OUTSIDE the repo).
# Run it from the repo folder:   bash infra/00_init_env.sh
# Press Enter to accept a [default]. Run it again any time (e.g. tomorrow inside the new repo:
# it picks up the new repo name automatically). Nothing personal is ever committed to Git.
set -euo pipefail
ENV_FILE="$HOME/shop-ai.env"
[ -f "$ENV_FILE" ] && source "$ENV_FILE"

ask() { local v; read -rp "$1 [$2]: " v; echo "${v:-$2}"; }

# GitHub owner/repo from this clone (https://github.com/OWNER/REPO.git or git@github.com:OWNER/REPO.git)
URL=$(git config --get remote.origin.url 2>/dev/null || true); URL="${URL%.git}"
DEF_REPO="${URL##*/}"; O="${URL%/*}"; O="${O##*/}"; DEF_OWNER="${O##*:}"
# First open billing account you can use (your course / education account)
DEF_BILLING=$(gcloud billing accounts list --filter="open=true" --format="value(name.basename())" 2>/dev/null | head -n1)
USER_PART=$(whoami | tr -cd 'a-z0-9' | cut -c1-12)
DEF_PROJECT="${PROJECT_ID:-shopai-${USER_PART}-$(date +%m%d)}"

echo "Values are saved to $ENV_FILE"
P=$(ask "Project ID (new unique ID, or an existing project of yours)" "$DEF_PROJECT")
if ! [[ "$P" =~ ^[a-z][a-z0-9-]{4,28}[a-z0-9]$ ]]; then
  echo "Invalid project ID: 6-30 chars, lowercase letters, digits, hyphens, start with a letter"; exit 1
fi
B=$(ask "Billing account ID" "${BILLING_ACCOUNT:-$DEF_BILLING}")
GO=$(ask "GitHub owner" "${DEF_OWNER:-${GITHUB_OWNER:-}}")
GR=$(ask "GitHub repo"  "${DEF_REPO:-${GITHUB_REPO:-}}")
WD=$(ask "Frontend folder" "${WEB_DIR-web}")
AD=$(ask "Backend folder"  "${API_DIR-api}")
GD=$(ask "AI agent folder (type none if there is no separate agent)" "${AGENT_DIR-agent}")
GM=$(ask "Gemini model (one your key can use)" "${GEMINI_MODEL:-gemini-3.5-flash-lite}")
[ "$GD" = "none" ] && GD=""

cat > "$ENV_FILE" <<EOV
# Personal settings for the shop-ai scripts (created by infra/00_init_env.sh)
export PROJECT_ID="$P"
export BILLING_ACCOUNT="$B"
export GITHUB_OWNER="$GO"
export GITHUB_REPO="$GR"
export WEB_DIR="$WD"
export API_DIR="$AD"
export AGENT_DIR="$GD"
export GEMINI_MODEL="$GM"
EOV
# keep the Cloud Build connection found earlier (its region may differ from Cloud Run's)
[ -n "${CONN:-}" ] && echo "export CONN=\"$CONN\"" >> "$ENV_FILE"
[ -n "${CONN_REGION:-}" ] && echo "export CONN_REGION=\"$CONN_REGION\"" >> "$ENV_FILE"
echo; echo "Saved:"; cat "$ENV_FILE"
echo; echo "Next: bash infra/01_setup.sh"
