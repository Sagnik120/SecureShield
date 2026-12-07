# urls.sh  -  every address you need for testing, plus ready-to-paste test commands
#   bash infra/urls.sh
source "$(dirname "$0")/00_config.sh" >/dev/null
url_of() { gcloud run services describe "$1" --region="$REGION" --format="value(status.url)" 2>/dev/null; }
WEB=$(url_of web); API=$(url_of api); AGENT=$(url_of agent)
echo "== Open in your browser"
echo "  App (web):        $WEB"
echo "  API health:       $API/api/health"
echo "  API + database:   $API/api/health/db"
echo "  API version:      $API/api/v1/version"
echo "  API docs:         $API/api/docs"
[ -n "$AGENT" ] && echo "  Agent (private):  $AGENT   (Forbidden in a browser = correct)"
IP=$(gcloud compute addresses describe shop-ip --global --format="value(address)" 2>/dev/null)
[ -n "$IP" ] && echo "  Load balancer:    http://$IP"
echo
echo "== Paste in Cloud Shell"
echo "  bash infra/smoke_test.sh e2e $API      # only once /api/v1/assistant/chat exists"
echo "  curl -s $API/api/v1/version; echo"
echo
echo "== Where these are in the Console"
echo "  Cloud Run > click a service > the URL is at the top of the page"
