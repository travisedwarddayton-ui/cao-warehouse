"""Deploy N8N workflow via the public API."""

import json
import os
import sys

import httpx
from dotenv import load_dotenv

load_dotenv()


def deploy_workflow(flow_path: str):
    base_url = os.environ.get("N8N_BASE_URL", "http://localhost:5678")
    api_key = os.environ.get("N8N_API_KEY")

    if not api_key:
        print("Error: N8N_API_KEY not set in environment")
        sys.exit(1)

    with open(flow_path) as f:
        workflow = json.load(f)

    headers = {
        "X-N8N-API-KEY": api_key,
        "Content-Type": "application/json",
    }

    # Check if workflow already exists by name
    resp = httpx.get(
        f"{base_url}/api/v1/workflows",
        headers=headers,
        params={"limit": 100},
    )
    resp.raise_for_status()

    existing = None
    for wf in resp.json().get("data", []):
        if wf["name"] == workflow["name"]:
            existing = wf
            break

    if existing:
        # Update existing workflow
        wf_id = existing["id"]
        resp = httpx.put(
            f"{base_url}/api/v1/workflows/{wf_id}",
            headers=headers,
            json=workflow,
        )
        resp.raise_for_status()
        print(f"Updated workflow '{workflow['name']}' (id: {wf_id})")
    else:
        # Create new workflow
        resp = httpx.post(
            f"{base_url}/api/v1/workflows",
            headers=headers,
            json=workflow,
        )
        resp.raise_for_status()
        wf_id = resp.json()["id"]
        print(f"Created workflow '{workflow['name']}' (id: {wf_id})")

    # Activate the workflow
    resp = httpx.post(
        f"{base_url}/api/v1/workflows/{wf_id}/activate",
        headers=headers,
    )
    resp.raise_for_status()
    print(f"Workflow activated: {base_url}/workflow/{wf_id}")


if __name__ == "__main__":
    if len(sys.argv) > 1:
        flow_path = sys.argv[1]
    else:
        # Deploy all flows
        flows_dir = os.path.join(os.path.dirname(__file__), "..", "flows")
        for f in sorted(os.listdir(flows_dir)):
            if f.endswith(".json"):
                print(f"\n--- Deploying {f} ---")
                deploy_workflow(os.path.join(flows_dir, f))
        sys.exit(0)

    deploy_workflow(flow_path)
