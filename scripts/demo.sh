#!/usr/bin/env bash
set -euo pipefail

BASE_URL="${1:-http://localhost:5678/webhook/store-ops}"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
printf '{}' > "$TMP/approvals.json"

for file in "$ROOT"/sample-events/*.json; do
  name="$(basename "$file" .json)"

  python3 -c '
import json, sys
event = json.load(open(sys.argv[1], encoding="utf-8"))
approvals = json.load(open(sys.argv[2], encoding="utf-8"))
raw = json.dumps(event)
for token, value in approvals.items():
    raw = raw.replace(token, value)
json.dump(json.loads(raw), open(sys.argv[3], "w", encoding="utf-8"))
' "$file" "$TMP/approvals.json" "$TMP/payload.json"

  code="$(curl -sS -X POST "$BASE_URL" -H 'Content-Type: application/json' --data-binary @"$TMP/payload.json" -o "$TMP/response.json" -w '%{http_code}')"

  python3 -c '
import json, sys
name, response_path, approvals_path = sys.argv[1], sys.argv[2], sys.argv[3]
try:
    body = json.load(open(response_path, encoding="utf-8"))
except (OSError, json.JSONDecodeError):
    body = {}
approvals = json.load(open(approvals_path, encoding="utf-8"))
updated = False
if name == "02-lead-warm" and isinstance(body.get("approval_id"), str) and body["approval_id"]:
    approvals["$APPROVAL_2"] = body["approval_id"]
    updated = True
if name == "04-message-support" and isinstance(body.get("approval_id"), str) and body["approval_id"]:
    approvals["$APPROVAL_4"] = body["approval_id"]
    updated = True
if updated:
    json.dump(approvals, open(approvals_path, "w", encoding="utf-8"))
' "$name" "$TMP/response.json" "$TMP/approvals.json"

  python3 -c '
import json, sys
code, name, response_path = sys.argv[1], sys.argv[2], sys.argv[3]
try:
    body = json.load(open(response_path, encoding="utf-8"))
except (OSError, json.JSONDecodeError):
    body = {}
decision = body.get("decision") or body.get("status") or "unknown"
data = body.get("data") if isinstance(body.get("data"), dict) else {}
detail = data.get("action") or data.get("route")
if detail is None and data.get("new_count") is not None:
    detail = "new_count=" + str(data.get("new_count"))
if detail is None and isinstance(data.get("status"), str):
    detail = data["status"]
if detail is None:
    report = body.get("report") if isinstance(body.get("report"), dict) else data.get("report")
    if isinstance(report, dict):
        detail = "events_processed=" + str(report.get("events_processed"))
if detail is None:
    errors = body.get("errors")
    if isinstance(errors, list) and errors:
        detail = ",".join(str(e) for e in errors)
if detail is None:
    detail = "-"
print(f"{name} -> HTTP {code} {decision} ({detail})")
' "$code" "$name" "$TMP/response.json"
done
