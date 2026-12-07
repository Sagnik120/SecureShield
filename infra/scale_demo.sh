# scale_demo.sh  -  show Cloud Run autoscaling + load balancing to an audience.
#   bash infra/scale_demo.sh prep            make the api scale out quickly (5 requests per container)
#   bash infra/scale_demo.sh load [sec] [users] [path]   send traffic (default 180s, 60 users, /api/health/db)
#   bash infra/scale_demo.sh instances [min]  how many containers served requests in the last N minutes
#   bash infra/scale_demo.sh armor            via the load balancer: show rate limiting (HTTP 429), needs 05_*
#   bash infra/scale_demo.sh reset           back to normal settings (80 requests per container)
#   bash infra/scale_demo.sh idle            between demos: 0 minimum containers for api + agent (cheapest; first request ~5-10s slower)
set -euo pipefail
source "$(dirname "$0")/00_config.sh" >/dev/null
API=$(gcloud run services describe api --region="$REGION" --format="value(status.url)")

case "${1:-}" in
  prep)
    # Low concurrency = each container accepts only 5 requests at once, so 60 users need ~12 containers.
    gcloud run services update api --region="$REGION" --concurrency=5 --min-instances=1 --max-instances=20
    echo "api now: 5 concurrent requests per container, 1 to 20 containers. Next: bash infra/scale_demo.sh load"
    ;;
  load)
    python3 "$(dirname "$0")/load_test.py" "${API}${4:-/api/health/db}" "${2:-180}" "${3:-60}"
    ;;
  instances)
    MIN="${2:-5}"
    SINCE=$(date -u -d "-${MIN} min" +%Y-%m-%dT%H:%M:%SZ 2>/dev/null || date -u -v-"${MIN}"M +%Y-%m-%dT%H:%M:%SZ)
    echo "Requests per container (instanceId) for the api in the last ${MIN} minutes:"
    gcloud logging read "resource.type=cloud_run_revision AND resource.labels.service_name=api AND logName:run.googleapis.com%2Frequests AND timestamp>=\"$SINCE\"" \
      --limit=20000 --format="value(labels.instanceId)" | sort | uniq -c | sort -rn | awk '{printf "  %6d requests  container ...%s\n", $1, substr($2, length($2)-11)} END {print "  => " NR " different containers"}'
    ;;
  armor)
    IP=$(gcloud compute addresses describe shop-ip --global --format="value(address)" 2>/dev/null || true)
    [ -z "$IP" ] && { echo "No load balancer yet. Run: bash infra/05_lb_armor_optional.sh"; exit 1; }
    echo "Sending 100 quick requests through the load balancer http://$IP (limit is 60 per minute per IP):"
    for i in $(seq 100); do curl -s -o /dev/null -w "%{http_code}\n" "http://$IP/api/health"; done | sort | uniq -c
    echo "200 = allowed, 429 = blocked by Cloud Armor rate limit"
    echo "SQL injection test (expect 403):"; curl -s -o /dev/null -w "%{http_code}\n" "http://$IP/api/health?id=1'%20OR%201=1--"
    ;;
  reset)
    gcloud run services update api --region="$REGION" --concurrency=80 --min-instances=1 --max-instances=10
    gcloud run services update agent --region="$REGION" --min-instances=1 >/dev/null
    echo "api back to normal: 80 concurrent requests per container, 1 to 10 containers."
    ;;
  idle)
    gcloud run services update api --region="$REGION" --min-instances=0 >/dev/null
    gcloud run services update agent --region="$REGION" --min-instances=0 >/dev/null
    echo "api and agent now scale to zero when unused. Before the demo run: bash infra/scale_demo.sh reset"
    ;;
  *) sed -n 2,8p "$0"; exit 1 ;;
esac
