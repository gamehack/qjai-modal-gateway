"""Authenticated serverless gateway. MVP permits only the verified smoke Agent."""
from datetime import date
from typing import Literal

import modal
from modal import exception
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict, Field

APP_NAME = "qjai-modal-gateway"
AGENTS = {"smoke": ("qjai-agent-template", "run_smoke")}
DICT_NAME = "qjai-modal-gateway-jobs-v1"

class JobRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    agent: Literal["smoke"]
    run_id: str = Field(min_length=1, max_length=128, pattern=r"^[a-zA-Z0-9_.:-]+$")
    business_date: date


class ModalBackend:
    def __init__(self):
        self.jobs = modal.Dict.from_name(DICT_NAME, create_if_missing=True)

    def reserve(self, key, record):
        return self.jobs.put(key, record, skip_if_exists=True)

    def save(self, key, record):
        self.jobs.put(key, record)

    def load(self, key):
        return self.jobs.get(key)

    def spawn(self, agent, run_id, business_date):
        fn = modal.Function.from_name(*AGENTS[agent])
        return fn.spawn(run_id, business_date).object_id

    def poll(self, call_id):
        return modal.FunctionCall.from_id(call_id).get(timeout=0)


def create_api(backend):
    web = FastAPI(title="QJAI Modal Gateway", version="0.1.0",
                  docs_url=None, redoc_url=None, openapi_url=None)

    @web.get("/v1/health")
    def health():
        return {"status": "ok", "service": APP_NAME}

    @web.get("/v1/agents")
    def agents():
        return {"agents": list(AGENTS)}

    @web.post("/v1/jobs", status_code=202)
    def submit(data: JobRequest):
        key = data.run_id
        record = {"job_id": key, "agent": data.agent,
                  "business_date": data.business_date.isoformat(),
                  "status": "unknown", "call_id": None}
        # Atomic reservation prevents duplicate submissions, including after
        # ambiguous transport failures. Never automatically release a reservation.
        if not backend.reserve(key, record):
            previous = backend.load(key)
            if previous is None:
                raise HTTPException(503, "Reservation state unavailable")
            if any(previous[k] != record[k] for k in ("agent", "business_date")):
                raise HTTPException(409, "run_id already used with different parameters")
            return previous
        try:
            call_id = backend.spawn(data.agent, key, record["business_date"])
        except Exception:
            # A spawn may have succeeded remotely even if the response was lost.
            # Preserve the reservation and require manual reconciliation.
            return record
        record.update(call_id=call_id, status="submitted")
        # If storage fails, do not spawn again. Return the call ID for diagnostics.
        try:
            backend.save(key, record)
        except Exception:
            return {**record, "status": "unknown", "error_type": "RegistryWriteFailed"}
        return record

    @web.get("/v1/jobs/{job_id}")
    def status(job_id: str):
        record = backend.load(job_id)
        if record is None:
            raise HTTPException(404, "Unknown job")
        if record["status"] in ("succeeded", "failed", "expired"):
            return record
        if not record.get("call_id"):
            return record
        try:
            result = backend.poll(record["call_id"])
        except exception.FunctionTimeoutError:
            updated = {**record, "status": "failed", "error_type": "FunctionTimeoutError"}
        except exception.OutputExpiredError:
            updated = {**record, "status": "expired"}
        except (exception.TimeoutError, TimeoutError):
            return {**record, "status": "pending"}
        except exception.Error as exc:
            return {**record, "status": "unknown", "error_type": type(exc).__name__}
        except Exception as exc:
            # Conservative: an unexpected error is not evidence that retry is safe.
            return {**record, "status": "unknown", "error_type": type(exc).__name__}
        else:
            if (isinstance(result, dict) and result.get("status") == "succeeded"
                    and result.get("mode") == "smoke" and result.get("run_id") == job_id
                    and result.get("business_date") == record["business_date"]):
                updated = {**record, "status": "succeeded", "result": result}
            else:
                updated = {**record, "status": "unknown", "error_type": "InvalidAgentResult"}
        if updated["status"] in ("succeeded", "failed", "expired"):
            backend.save(job_id, updated)
        return updated

    return web


app = modal.App(APP_NAME)
image = modal.Image.debian_slim(python_version="3.12").pip_install("fastapi==0.128.0")

@app.function(image=image, cpu=0.125, memory=256, min_containers=0,
              max_containers=1, scaledown_window=2, timeout=30, retries=0)
@modal.asgi_app(requires_proxy_auth=True)
def api():
    return create_api(ModalBackend())
