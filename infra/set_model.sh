# set_model.sh  -  switch the Gemini model without rebuilding anything
#   bash infra/set_model.sh gemini-3.5-flash-lite
#   bash infra/set_model.sh            (lists the models your key can use)
set -euo pipefail
source "$(dirname "$0")/00_config.sh" >/dev/null
if [ -z "${1:-}" ]; then
  K=$(gcloud secrets versions access latest --secret=gemini-api-key)
  echo "Models your key can use (generateContent):"
  curl -s -H "x-goog-api-key: $K" "https://generativelanguage.googleapis.com/v1beta/models?pageSize=200" \
    | grep -E '"name"|generateContent' | grep -B1 generateContent | grep '"name"' \
    | sed -E 's/.*"models\/([^"]+)".*/  \1/'
  echo "Then: bash infra/set_model.sh <model-name>"; exit 0
fi
SVC=agent; [ -z "$AGENT_DIR" ] && SVC=api           # no agent service: AI runs inside api
gcloud run services update "$SVC" --region="$REGION" --update-env-vars="GEMINI_MODEL=$1" >/dev/null
gcloud run services update-traffic "$SVC" --region="$REGION" --to-latest >/dev/null
sed -i '/^export GEMINI_MODEL=/d' "$HOME/shop-ai.env"; echo "export GEMINI_MODEL=\"$1\"" >> "$HOME/shop-ai.env"
echo "$SVC now uses $1 (new revision serving 100%). Test: bash infra/urls.sh -> e2e line"
