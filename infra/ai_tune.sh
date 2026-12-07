# ai_tune.sh  -  tune the deployed knowledge assistant (agent). Run in Cloud Shell from the repo folder.
#   bash infra/ai_tune.sh threshold [0.55]   lower the relevance cutoff (default 0.65 is too strict for Gemini embeddings)
#   bash infra/ai_tune.sh reindex            re-embed every knowledge document with the agent's current embedding model
#   bash infra/ai_tune.sh ask "question"     ask the agent directly as the demo customer and print the raw answer
set -euo pipefail
source "$(dirname "$0")/00_config.sh" >/dev/null
AGENT=$(gcloud run services describe agent --region="$REGION" --format="value(status.url)")
ID=$(gcloud auth print-identity-token)   # you (project owner) may call the private agent
call() { curl -s -H "X-Serverless-Authorization: Bearer $ID" -H "Content-Type: application/json" "$@"; }
login() { call -X POST "$AGENT/api/auth/login" -d "{\"email\":\"$1\",\"password\":\"${DEMO_PASSWORD:-Demo@1234}\"}" \
          | python3 -c 'import sys,json; print(json.load(sys.stdin)["access_token"])'; }

case "${1:-}" in
  threshold)
    gcloud run services update agent --region="$REGION" --update-env-vars="RAG_MEDIUM_THRESHOLD=${2:-0.55}"
    echo "Agent relevance cutoff is now ${2:-0.55}."
    ;;
  reindex)
    TOKEN=$(login admin@secureshield.example)
    IDS=$(call "$AGENT/api/rag/documents" -H "Authorization: Bearer $TOKEN" | python3 -c 'import sys,json; print(" ".join(str(d["id"]) for d in json.load(sys.stdin)))')
    for i in $IDS; do
      call -X POST "$AGENT/api/rag/documents/$i/reindex" -H "Authorization: Bearer $TOKEN" \
        | python3 -c 'import sys,json; d=json.load(sys.stdin); print(" ", d.get("id"), d.get("document_id"), d.get("indexing_status"), d.get("indexing_error") or "")'
    done
    ;;
  ask)
    TOKEN=$(login neha.kulkarni@example.com)
    call -X POST "$AGENT/api/rag/query" -H "Authorization: Bearer $TOKEN" -d "{\"question\":\"${2:-Is maternity covered?}\"}" | python3 -m json.tool
    ;;
  *) sed -n 2,5p "$0"; exit 1 ;;
esac
