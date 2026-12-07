# 07_new_repo.sh  -  REUSE tonight's setup for tomorrow's repo (keeps project, IAM, secrets,
#                    service settings, URLs, load balancer and Cloud Armor exactly as they are)
#   1) in the NEW repo folder: bash infra/00_init_env.sh  (Enter keeps your project and billing;
#      it picks up the new repo name; set the folder names; "none" = no agent)
#   2) bash infra/07_new_repo.sh switch   reset services to "hello", re-point CI to the new repo
#   3) bash infra/07_new_repo.sh db       (optional) new Neon database URL for both services
#   4) push the new repo's code to main   (or: bash infra/run_deploys.sh)
#   5) bash infra/07_new_repo.sh clean    delete rehearsal revisions so history starts today
set -euo pipefail
source "$(dirname "$0")/00_config.sh" >/dev/null
HELLO="us-docker.pkg.dev/cloudrun/container/hello"
CMD="${1:-help}"

case "$CMD" in
  switch)
    # a) old triggers point at the rehearsal repo: remove them
    #    (look in every region we may have used, so none is left pointing at the old repo)
    for R in $(echo "$CONN_REGION $REGION asia-south1 asia-south2 asia-southeast2 asia-east1 us-central1 europe-west1" | tr ' ' '\n' | awk '!seen[$0]++'); do
      for SVC in web api agent; do
        gcloud builds triggers delete "deploy-${SVC}" --region="$R" --quiet >/dev/null 2>&1 \
          && echo "deleted old trigger deploy-${SVC} ($R)"
      done
    done
    # b) serve the neutral "hello" image again (settings, secrets, URLs unchanged) + drop old tags
    for SVC in $(active_services); do
      if ! gcloud run services describe "$SVC" --region="$REGION" >/dev/null 2>&1; then
        echo "Service $SVC does not exist yet:"
        echo "run  bash infra/03_first_deploy.sh  then switch again"; exit 1
      fi
      gcloud run services update-traffic "$SVC" --region="$REGION" --clear-tags >/dev/null || true
      gcloud run deploy "$SVC" --image="$HELLO" --region="$REGION" --quiet >/dev/null
      echo "reset: $SVC"
    done
    # b2) no separate AI service this time: remove agent, give the Gemini key to api instead
    if [ -z "$AGENT_DIR" ]; then
      gcloud run services delete agent --region="$REGION" --quiet 2>/dev/null \
        && echo "deleted: agent"
      gcloud secrets add-iam-policy-binding gemini-api-key --member="serviceAccount:${API_SA}" \
        --role=roles/secretmanager.secretAccessor >/dev/null
      gcloud run services update api --region="$REGION" --quiet \
        --update-secrets="GEMINI_API_KEY=gemini-api-key:latest" \
        --update-env-vars="GEMINI_MODEL=${GEMINI_MODEL},AGENT_URL=none" >/dev/null
      echo "api now holds the Gemini key (AI runs inside the backend)"
    fi
    # c) link the new repo and create fresh triggers (same script as the first time)
    bash "$(dirname "$0")/04_github_cicd.sh" ;;
  db)
    read -rsp "NEW Neon POOLED connection string: " DB_URL; echo
    printf '%s' "$DB_URL" | gcloud secrets versions add database-url --data-file=-
    # Secrets marked :latest are read when an instance starts: roll a new revision to pick it up
    for SVC in $(active_services); do
      [ "$SVC" = web ] && continue
      gcloud run services update "$SVC" --region="$REGION" \
        --update-env-vars="CONFIG_REV=$(date +%s)" >/dev/null && echo "restarted: $SVC"
    done ;;
  clean)
    # Delete every revision that is not serving traffic (rehearsal history). Serving ones stay.
    for SVC in $(active_services); do
      SERVING=$(gcloud run services describe "$SVC" --region="$REGION" \
        --format="value(status.traffic[].revisionName)" | tr ';' '\n')
      ALL=$(gcloud run revisions list --service="$SVC" --region="$REGION" \
        --format="value(metadata.name)")
      for REV in $ALL; do
        echo "$SERVING" | grep -qx "$REV" && continue
        gcloud run revisions delete "$REV" --region="$REGION" --quiet >/dev/null \
          && echo "deleted $REV"
      done
    done ;;
  *) echo "usage: bash infra/07_new_repo.sh switch | db | clean" ;;
esac
