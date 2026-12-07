# 06_phase.sh  -  show the panel each phase, and roll back in seconds
#   bash infra/06_phase.sh tag phase2        tag what is live now as "phase2" (its own URL)
#   bash infra/06_phase.sh list              revisions, tags and traffic of every service
#   bash infra/06_phase.sh rollback api REV  send 100% of api traffic to an older revision
#   bash infra/06_phase.sh latest api        send traffic back to the newest revision
# Console twin: Cloud Run > service > Revisions tab > Manage traffic / Edit tags
set -euo pipefail
source "$(dirname "$0")/00_config.sh" >/dev/null
CMD="${1:-list}"
case "$CMD" in
  tag)
    TAG="${2:?give a tag, e.g. phase2}"
    for SVC in $(active_services); do
      REV=$(gcloud run services describe "$SVC" --region="$REGION" --format="value(status.latestReadyRevisionName)")
      gcloud run services update-traffic "$SVC" --region="$REGION" --update-tags="${TAG}=${REV}" >/dev/null
      URL=$(gcloud run services describe "$SVC" --region="$REGION" --format=json | python3 -c '
import json, sys
t = [x for x in json.load(sys.stdin)["status"].get("traffic", []) if x.get("tag") == sys.argv[1]]
print(t[0]["url"] if t else "")' "$TAG")
      echo "$SVC  $REV  ->  $URL"
    done ;;
  list)
    for SVC in $(active_services); do
      echo "== $SVC"
      gcloud run revisions list --service="$SVC" --region="$REGION" --limit=6 \
        --format="table(metadata.name, metadata.labels.commit, metadata.creationTimestamp.date('%H:%M'))"
      gcloud run services describe "$SVC" --region="$REGION" \
        --format="table(status.traffic[].revisionName, status.traffic[].percent, status.traffic[].tag)"
    done ;;
  rollback)
    gcloud run services update-traffic "${2:?service}" --region="$REGION" --to-revisions="${3:?revision}=100" ;;
  latest)
    gcloud run services update-traffic "${2:?service}" --region="$REGION" --to-latest ;;
  *) echo "usage: tag NAME | list | rollback SERVICE REVISION | latest SERVICE" ;;
esac
