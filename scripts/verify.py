#!/usr/bin/env python3
import argparse
import http.cookiejar
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request

IMAGE_DEFAULT = "n8nio/n8n:3.5.6"
CONTAINER = "n8n-verify"
PORT = 5678
OWNER_EMAIL = "demo@example.com"
OWNER_PASSWORD = "DemoPass1234"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SAMPLE_DIR = os.path.join(ROOT, "sample-events")
SAMPLES = [
    "01-lead-hot.json",
    "02-lead-warm.json",
    "03-lead-duplicate.json",
    "04-message-support.json",
    "05-message-spam.json",
    "06-order-normal.json",
    "07-order-high-value.json",
    "08-feed-run-1.json",
    "09-feed-run-2.json",
    "10-feed-run-2-again.json",
    "11-approval-approve.json",
    "12-approval-reject.json",
    "13-report.json",
    "14-invalid-type.json",
]
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")

failures = []
total = 0
SCENARIOS = {}


def check(cond, msg):
    global total
    total += 1
    if cond:
        print(f"PASS {msg}")
    else:
        failures.append(msg)
        print(f"FAIL {msg}")


def flush():
    global total, failures
    n, m = total, len(failures)
    print(f"{n} checks, {m} failed")
    total = 0
    failures = []
    return m


class Harness:
    def __init__(self, image):
        self.image = image
        self.volume = f"n8n_verify_{os.getpid()}"
        self.base = f"http://localhost:{PORT}"
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

    def _docker(self, *args):
        return subprocess.run(["docker", *args], capture_output=True, text=True)

    def __enter__(self):
        self._docker("rm", "-f", CONTAINER)
        self._docker("volume", "rm", self.volume)
        run = self._docker(
            "run", "-d", "--rm",
            "--name", CONTAINER,
            "-p", f"{PORT}:5678",
            "-v", f"{self.volume}:/home/node/.n8n",
            "-e", "N8N_DIAGNOSTICS_ENABLED=false",
            "-e", "N8N_PERSONALIZATION_ENABLED=false",
            self.image,
        )
        if run.returncode != 0:
            raise RuntimeError(run.stderr.strip() or run.stdout.strip())
        self._wait_ready()
        self.api("POST", "/rest/owner/setup", {
            "email": OWNER_EMAIL,
            "firstName": "Demo",
            "lastName": "User",
            "password": OWNER_PASSWORD,
        })
        self.api("POST", "/rest/login", {
            "emailOrLdapLoginId": OWNER_EMAIL,
            "password": OWNER_PASSWORD,
        })
        for cookie in self.jar:
            cookie.secure = False
        return self

    def __exit__(self, exc_type, exc, tb):
        self._docker("rm", "-f", CONTAINER)
        self._docker("volume", "rm", self.volume)
        return False

    def _wait_ready(self):
        for _ in range(120):
            try:
                status, raw = self._request("GET", "/rest/settings", timeout=5)
                if status == 200 and '"data"' in raw:
                    return
            except (urllib.error.URLError, OSError):
                pass
            time.sleep(2)
        raise RuntimeError("n8n did not become ready")

    def _request(self, method, path, body=None, timeout=30):
        data = None
        headers = {}
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(self.base + path, data=data, headers=headers, method=method)
        try:
            with self.opener.open(req, timeout=timeout) as resp:
                return resp.status, resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode("utf-8", errors="replace")

    def api(self, method, path, body=None):
        status, raw = self._request(method, path, body)
        if status >= 400:
            raise RuntimeError(raw)
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return {"raw": raw}

    def post_webhook(self, path, payload):
        for attempt in range(30):
            status, raw = self._request("POST", path, payload, timeout=60)
            if status == 404 and "not registered" in raw and attempt < 29:
                time.sleep(0.5)
                continue
            break
        try:
            parsed = json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            parsed = {"raw": raw}
        return status, parsed

    def _create_workflow(self, wf):
        body = {
            "name": wf["name"],
            "nodes": wf.get("nodes", []),
            "connections": wf.get("connections", {}),
            "settings": wf.get("settings", {}),
        }
        data = self.api("POST", "/rest/workflows", body)
        created = data.get("data", data)
        return created["id"], created["versionId"]

    def import_workflow(self, path, links=None):
        with open(path, encoding="utf-8") as f:
            wf = json.load(f)
        if links:
            for node in wf.get("nodes", []):
                target = links.get(node.get("name"))
                if target:
                    sub_id, sub_name = target
                    node.setdefault("parameters", {})["workflowId"] = {
                        "__rl": True,
                        "value": sub_id,
                        "mode": "list",
                        "cachedResultName": sub_name,
                    }
        return self._create_workflow(wf)

    def activate(self, wf_id, version_id):
        self.api("POST", f"/rest/workflows/{wf_id}/activate", {"versionId": version_id})

    def make_driver(self, key, sub_id, sub_name):
        wf = {
            "name": f"driver-{key}",
            "nodes": [
                {
                    "parameters": {
                        "httpMethod": "POST",
                        "path": f"driver-{key}",
                        "responseMode": "responseNode",
                        "options": {},
                    },
                    "id": "d0b6e4a1-0000-4000-8000-000000000001",
                    "name": "Webhook",
                    "type": "n8n-nodes-base.webhook",
                    "typeVersion": 2,
                    "position": [0, 0],
                },
                {
                    "parameters": {
                        "jsCode": "return [{json: $json.body}];",
                    },
                    "id": "d0b6e4a1-0000-4000-8000-000000000004",
                    "name": "Unwrap",
                    "type": "n8n-nodes-base.code",
                    "typeVersion": 2,
                    "position": [220, 0],
                },
                {
                    "parameters": {
                        "workflowId": {
                            "__rl": True,
                            "value": sub_id,
                            "mode": "list",
                            "cachedResultName": sub_name,
                        },
                        "options": {},
                    },
                    "id": "d0b6e4a1-0000-4000-8000-000000000002",
                    "name": "Execute",
                    "type": "n8n-nodes-base.executeWorkflow",
                    "typeVersion": 1.4,
                    "position": [440, 0],
                },
                {
                    "parameters": {
                        "respondWith": "json",
                        "responseBody": "={{ $json }}",
                        "options": {},
                    },
                    "id": "d0b6e4a1-0000-4000-8000-000000000003",
                    "name": "Respond",
                    "type": "n8n-nodes-base.respondToWebhook",
                    "typeVersion": 1.5,
                    "position": [660, 0],
                },
            ],
            "connections": {
                "Webhook": {"main": [[{"node": "Unwrap", "type": "main", "index": 0}]]},
                "Unwrap": {"main": [[{"node": "Execute", "type": "main", "index": 0}]]},
                "Execute": {"main": [[{"node": "Respond", "type": "main", "index": 0}]]},
            },
            "settings": {"executionOrder": "v1"},
        }
        wf_id, version_id = self._create_workflow(wf)
        self.activate(wf_id, version_id)


def run_scenario(name, fn, image):
    with Harness(image) as h:
        fn(h)
        return flush()


def check_samples():
    for name in SAMPLES:
        path = os.path.join(SAMPLE_DIR, name)
        try:
            with open(path, encoding="utf-8") as f:
                event = json.load(f)
        except (OSError, json.JSONDecodeError) as e:
            check(False, f"{name} parses as JSON ({e})")
            continue
        check(isinstance(event, dict), f"{name} is a JSON object")
        check(isinstance(event.get("type"), str) and event.get("type") != "", f"{name} has type")
        check(isinstance(event.get("payload"), dict), f"{name} has payload object")
        emails = EMAIL_RE.findall(json.dumps(event))
        bad = [e for e in emails if not (e.lower().endswith("@example.com") or e.lower().endswith(".example"))]
        check(not bad, f"{name} has no non-example emails" + (f" ({bad})" if bad else ""))
    return flush()


def self_test(image):
    with Harness(image) as h:
        data = h.api("GET", "/rest/workflows")
    check(isinstance(data, dict) and "data" in data, "authenticated GET /rest/workflows returns data")
    if flush():
        return 1
    print("harness ok")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="n8n store ops orchestrator assertion harness")
    parser.add_argument("--scenario", action="append", default=[])
    parser.add_argument("--image", default=os.environ.get("N8N_IMAGE", IMAGE_DEFAULT))
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--check-samples", action="store_true")
    args = parser.parse_args(argv)
    if args.check_samples:
        return 1 if check_samples() else 0
    if args.self_test:
        return self_test(args.image)
    names = args.scenario or list(SCENARIOS)
    if not names:
        print("no scenarios registered")
        return 1
    unknown = [n for n in names if n not in SCENARIOS]
    if unknown:
        print(f"unknown scenario: {', '.join(unknown)}")
        return 1
    failed = 0
    for name in names:
        failed += run_scenario(name, SCENARIOS[name], args.image)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
