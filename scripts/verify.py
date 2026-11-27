"""Authenticated one-shot end-to-end check. Never print credential values."""
import datetime
import os
import time

import httpx
import modal


def main():
    url = modal.Function.from_name("qjai-modal-gateway", "api").get_web_url()
    if not url:
        raise RuntimeError("Web URL not available")
    print("Gateway URL:", url, flush=True)
    headers = {"Modal-Key": os.environ["MODAL_PROXY_KEY"],
               "Modal-Secret": os.environ["MODAL_PROXY_SECRET"]}
    with httpx.Client(base_url=url, timeout=30, follow_redirects=False) as client:
        denied = client.get("/v1/health")
        assert denied.status_code in (401, 403), f"Unexpected unauthenticated status: {denied.status_code}"
        health = client.get("/v1/health", headers=headers)
        health.raise_for_status()
        assert health.json()["status"] == "ok"
        payload = {"agent": "smoke",
                   "run_id": "gateway-gha-" + os.environ["GITHUB_RUN_ID"] + "-" + os.environ["GITHUB_RUN_ATTEMPT"],
                   "business_date": datetime.datetime.now(datetime.timezone.utc).date().isoformat()}
        submitted = client.post("/v1/jobs", json=payload, headers=headers)
        submitted.raise_for_status()
        job = submitted.json()
        assert job["status"] == "submitted" and job["call_id"]
        duplicate = client.post("/v1/jobs", json=payload, headers=headers)
        duplicate.raise_for_status()
        assert duplicate.json()["call_id"] == job["call_id"]
        assert client.get("/v1/jobs/not-registered", headers=headers).status_code == 404
        print("Call ID:", job["call_id"], flush=True)
        for _ in range(24):
            time.sleep(5)
            response = client.get("/v1/jobs/" + job["job_id"], headers=headers)
            response.raise_for_status()
            result = response.json()
            if result["status"] == "succeeded":
                assert result["result"]["run_id"] == payload["run_id"]
                print("Gateway end-to-end acceptance passed", flush=True)
                return
            if result["status"] not in ("submitted", "pending"):
                raise RuntimeError("Unexpected job state: " + result["status"])
        raise TimeoutError("Job still pending: inspect original call; do not resubmit")


if __name__ == "__main__":
    main()
