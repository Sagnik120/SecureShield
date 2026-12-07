# fix_agent_access.sh  -  (re)apply who may call the private agent. Safe to run any time.
#   bash infra/fix_agent_access.sh
set -euo pipefail
source "$(dirname "$0")/00_config.sh" >/dev/null
for SA in "$API_SA" "$DEPLOY_SA"; do
  gcloud run services add-iam-policy-binding agent --region="$REGION" \
    --member="serviceAccount:${SA}" --role=roles/run.invoker >/dev/null && echo "invoker: $SA"
done
AUD=$(gcloud run services describe agent --region="$REGION" \
  --format="value(metadata.annotations['run.googleapis.com/custom-audiences'])")
case "$AUD" in
  *shop-agent*) echo "custom audience shop-agent: already set" ;;
  *) gcloud run services update agent --region="$REGION" --add-custom-audiences=shop-agent >/dev/null \
       && echo "custom audience shop-agent: added" ;;
esac
echo "Done. Re-run the agent pipeline:  bash infra/run_deploys.sh agent"
