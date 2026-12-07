# fix_agent_jwt.sh  -  one-off fix for an existing deployment: the agent must use the SAME JWT_SECRET as the api,
# otherwise it rejects every login token (Ask SecureShield then fails / logs the user out).
#   bash infra/fix_agent_jwt.sh
set -euo pipefail
source "$(dirname "$0")/00_config.sh"

echo "1/3 Let agent-sa read the jwt-secret"
gcloud secrets add-iam-policy-binding jwt-secret --member="serviceAccount:${AGENT_SA}" \
  --role=roles/secretmanager.secretAccessor >/dev/null

echo "2/3 Give the agent the api's JWT_SECRET (new revision, no downtime)"
gcloud run services update agent --region="$REGION" \
  --update-secrets="JWT_SECRET=jwt-secret:latest" --update-env-vars="ENVIRONMENT=production"

echo "3/3 Make sure only api-sa may call the agent, and the api knows the agent URL"
gcloud run services add-iam-policy-binding agent --region="$REGION" \
  --member="serviceAccount:${API_SA}" --role=roles/run.invoker >/dev/null
AGENT_URL=$(gcloud run services describe agent --region="$REGION" --format="value(status.url)")
gcloud run services update api --region="$REGION" --update-env-vars="AGENT_URL=${AGENT_URL}" >/dev/null
echo "Done. api -> $AGENT_URL . Log in again on the website and ask a question."
