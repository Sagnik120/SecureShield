# 08_warm.sh  -  demo mode: no cold starts anywhere
#   bash infra/08_warm.sh on    1 warm instance per service + ping Neon every 4 min (it sleeps after 5)
#   bash infra/08_warm.sh off   after the hackathon: services may scale to 0, stop the ping
# Console twin: Cloud Run > service > Edit > Minimum instances ; Cloud Scheduler > Jobs
set -euo pipefail
source "$(dirname "$0")/00_config.sh" >/dev/null
API_URL=$(gcloud run services describe api --region="$REGION" --format="value(status.url)")

case "${1:-}" in
  on)
    for SVC in $(active_services); do
      gcloud run services update "$SVC" --region="$REGION" --min=1 >/dev/null && echo "warm: $SVC (min 1)"
    done
    gcloud services enable cloudscheduler.googleapis.com
    gcloud scheduler jobs describe neon-keep-warm --location="$REGION" >/dev/null 2>&1 || \
      gcloud scheduler jobs create http neon-keep-warm --location="$REGION" \
        --schedule="*/4 * * * *" --http-method=GET --uri="${API_URL}/api/health/db" \
        --attempt-deadline=60s
    echo "Neon is pinged every 4 minutes via ${API_URL}/api/health/db" ;;
  off)
    for SVC in $(active_services); do
      gcloud run services update "$SVC" --region="$REGION" --min=0 >/dev/null && echo "scale-to-zero: $SVC"
    done
    gcloud scheduler jobs delete neon-keep-warm --location="$REGION" --quiet 2>/dev/null || true
    echo "Keep-warm stopped" ;;
  *) echo "usage: bash infra/08_warm.sh on | off" ;;
esac
