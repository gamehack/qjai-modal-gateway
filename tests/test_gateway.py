import unittest
from fastapi.testclient import TestClient
from modal import exception
from gateway import create_api


class Backend:
    def __init__(self):
        self.records = {}
        self.spawns = 0
        self.error = None
        self.spawn_error = False

    def reserve(self, key, value):
        if key in self.records:
            return False
        self.records[key] = dict(value)
        return True

    def save(self, key, value):
        self.records[key] = dict(value)

    def load(self, key):
        return self.records.get(key)

    def spawn(self, agent, run_id, business_date):
        self.spawns += 1
        if self.spawn_error:
            raise RuntimeError("ambiguous submission")
        return "fc-test"

    def poll(self, call_id):
        assert call_id == "fc-test"
        if self.error:
            raise self.error
        return {"status": "succeeded", "mode": "smoke", "run_id": "test-1",
                "business_date": "2026-11-27"}


class GatewayTests(unittest.TestCase):
    def setUp(self):
        self.backend = Backend()
        self.client = TestClient(create_api(self.backend))
        self.payload = {"agent": "smoke", "run_id": "test-1", "business_date": "2026-11-27"}

    def submit(self, **kwargs):
        return self.client.post("/v1/jobs", json={**self.payload, **kwargs})

    def test_health(self):
        self.assertEqual(self.client.get("/v1/health").json()["status"], "ok")
        self.assertEqual(self.client.get("/v1/agents").json()["agents"], ["smoke"])

    def test_submit_and_poll(self):
        self.assertEqual(self.submit().status_code, 202)
        result = self.client.get("/v1/jobs/test-1").json()
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(result["call_id"], "fc-test")

    def test_duplicate(self):
        self.submit()
        self.assertEqual(self.submit().json()["call_id"], "fc-test")
        self.assertEqual(self.backend.spawns, 1)
        self.assertEqual(self.submit(business_date="2026-11-28").status_code, 409)

    def test_validation(self):
        self.assertEqual(self.submit(agent="arbitrary").status_code, 422)
        self.assertEqual(self.submit(business_date="not-date").status_code, 422)
        self.assertEqual(self.submit(command="whoami").status_code, 422)
        self.assertEqual(self.submit(run_id="bad/id").status_code, 422)
        self.assertEqual(self.backend.spawns, 0)

    def test_unknown_job(self):
        self.assertEqual(self.client.get("/v1/jobs/fc-test").status_code, 404)

    def test_pending(self):
        self.submit()
        self.backend.error = TimeoutError()
        self.assertEqual(self.client.get("/v1/jobs/test-1").json()["status"], "pending")

    def test_function_timeout(self):
        self.submit()
        self.backend.error = exception.FunctionTimeoutError("test")
        self.assertEqual(self.client.get("/v1/jobs/test-1").json()["status"], "failed")

    def test_expired(self):
        self.submit()
        self.backend.error = exception.OutputExpiredError("test")
        self.assertEqual(self.client.get("/v1/jobs/test-1").json()["status"], "expired")

    def test_ambiguous_submission_no_retry(self):
        self.backend.spawn_error = True
        self.assertEqual(self.submit().json()["status"], "unknown")
        self.assertEqual(self.submit().json()["status"], "unknown")
        self.assertEqual(self.backend.spawns, 1)


if __name__ == "__main__":
    unittest.main()
