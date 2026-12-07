# 02_secrets.sh  -  ONE TIME: store secrets in Secret Manager and decide who may read them
# Console twin: Security > Secret Manager > Create secret ; secret > Permissions > Grant access
set -euo pipefail
source "$(dirname "$0")/00_config.sh"

put_secret () {   # put_secret NAME VALUE : create the secret, or add a new version if it exists
  if gcloud secrets describe "$1" >/dev/null 2>&1; then
    printf '%s' "$2" | gcloud secrets versions add "$1" --data-file=-
  else
    printf '%s' "$2" | gcloud secrets create "$1" --replication-policy=automatic --data-file=-
  fi
}

# Values are typed in (hidden), so they never appear in shell history or in Git
read -rsp "Neon POOLED connection string (host has -pooler): " DB_URL; echo
read -rsp "Gemini API key: " GEMINI_KEY; echo
put_secret database-url "$DB_URL"
put_secret gemini-api-key "$GEMINI_KEY"
put_secret jwt-secret "$(openssl rand -hex 32)"     # random 32-byte signing key

grant () {   # grant SECRET SERVICE_ACCOUNT
  gcloud secrets add-iam-policy-binding "$1" --member="serviceAccount:$2" \
    --role=roles/secretmanager.secretAccessor >/dev/null
}
grant database-url   "$API_SA";   grant jwt-secret "$API_SA"
grant database-url   "$AGENT_SA"; grant gemini-api-key "$AGENT_SA"
grant jwt-secret     "$AGENT_SA"   # agent must verify the same login tokens as the api
# web-sa gets no secrets at all: the frontend container has nothing to protect

echo "Secrets stored. Next: bash infra/03_first_deploy.sh"
