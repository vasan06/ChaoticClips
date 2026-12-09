"""Local API and worker integration tests. No provider credentials or network calls."""

from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
from unittest import TestCase
from unittest.mock import patch

from fastapi.testclient import TestClient

from . import main


class StudioTests(TestCase):
    def setUp(self):
        folder = TemporaryDirectory(prefix="chaoticclips-studio-test-")
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.runtime = self.root / "runtime"
        self.studio = main.Studio(self.runtime)
        self.calls = []
        app = main.create_app(self.runtime)
        app.state.studio = self.studio
        app.state.studio_root = self.runtime
        # HTTP tests operate against the real database without starting worker threads.
        self.client = TestClient(app)
        key = patch.object(main.research, "get_gemini_key", return_value=None)
        key.start()
        self.addCleanup(key.stop)

    def create_job(self, **brief):
        response = self.client.post("/api/jobs", json={"title": "Fixture video", **brief})
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def test_http_intake_settings_and_request_boundaries(self):
        self.assertEqual(self.client.get("/api/settings").json(), {
            "emergency_stop": False, "free_tier_confirmed": False, "gemini_configured": False,
        })
        self.assertEqual(self.client.get("/api/jobs", headers={"Host": "untrusted.example"}).status_code, 400)
        for origin in ("https://untrusted.example", "null"):
            write = self.client.put("/api/settings", headers={"Origin": origin}, json={"emergency_stop": True})
            self.assertEqual(write.status_code, 403)
        update = self.client.put("/api/settings", headers={"Origin": "http://testserver"}, json={"emergency_stop": True})
        self.assertEqual(update.status_code, 200, update.text)
        self.assertTrue(main.Studio(self.runtime).setting("emergency_stop"))
        with patch.object(main.keyring, "set_password") as store_key:
            rejected = self.client.put("/api/settings", json={"gemini_key": "test-only-value"})
            self.assertEqual(rejected.status_code, 422)
            store_key.assert_not_called()
        invalid_briefs = (
            {"title": "   "}, {"title": "Short", "duration": 31},
            {"title": "Short", "duration": 14}, {"title": "Long", "format": "long", "duration": 30},
        )
        for payload in invalid_briefs:
            self.assertEqual(self.client.post("/api/jobs", json=payload).status_code, 422)
        response = self.client.post("/api/jobs/batch", json={"briefs": [
            {"title": " Short "}, {"title": "Long", "format": "long", "language": "bilingual"},
        ]})
        self.assertEqual(response.status_code, 201, response.text)
        first, second = response.json()
        self.assertEqual((first["title"], first["brief"]["duration"]), ("Short", 24))
        self.assertEqual((second["brief"]["language"], second["brief"]["duration"]), ("bilingual", 480))
        self.assertEqual(len(self.client.get("/api/jobs").json()), 2)

    def test_active_pause_resume_completion_and_download(self):
        job_id = self.create_job()["id"]
        job_url = f"/api/jobs/{job_id}"
        entered = Event()
        release = Event()
        worker_errors = []

        def run_stage(stage, directory, brief):
            self.calls.append(stage)
            if len(self.calls) == 1:
                entered.set()
                if not release.wait(5):
                    raise AssertionError("Test worker release timed out")
            if stage == main.production.STAGES[-1]:
                (directory / "final.mp4").write_bytes(b"test-only video artifact")

        def step():
            try:
                self.studio.step()
            except Exception as error:
                worker_errors.append(error)

        with patch.object(main.production, "run_stage", side_effect=run_stage):
            worker = Thread(target=step, daemon=True)
            worker.start()
            try:
                self.assertTrue(entered.wait(5))
                self.assertEqual(self.client.get(job_url).json()["status"], "running")
                pause = self.client.put(f"{job_url}/pause")
                self.assertEqual(pause.status_code, 200, pause.text)
                self.assertEqual(pause.json()["pending_action"], "pause")
            finally:
                release.set()
                worker.join(5)
            self.assertFalse(worker.is_alive())
            self.assertFalse(worker_errors)
            self.assertEqual(main.Studio(self.runtime).get(job_id)["status"], "paused")
            self.assertFalse(self.studio.step())
            self.assertEqual(self.client.put(f"{job_url}/resume").json()["status"], "queued")
            for _ in main.production.STAGES[1:]:
                self.assertTrue(self.studio.step())
        self.assertEqual(self.calls, list(main.production.STAGES))
        result = self.client.get(job_url).json()
        self.assertEqual((result["status"], result["progress"], result["has_video"]), ("completed", 100, True))
        video = self.client.get(f"{job_url}/files/final.mp4", headers={"Range": "bytes=0-3"})
        self.assertEqual((video.status_code, video.content), (206, b"test"))
        self.assertEqual(self.client.get(f"{job_url}/files/unknown.mp4").status_code, 404)
        self.assertEqual(self.client.get(f"{job_url}/files/..%2F..%2Fstudio.sqlite3").status_code, 404)
        self.assertEqual(self.client.put(f"{job_url}/cancel").status_code, 409)

    def test_retry_redacts_key_and_restart_recovers_running_jobs(self):
        job_id = self.create_job()["id"]
        fake_key = "fixture-api-key-not-a-real-key"
        with patch.object(main.research, "get_gemini_key", return_value=fake_key):
            with patch.object(main.production, "run_stage", side_effect=TimeoutError(f"Timed out using {fake_key}")):
                self.assertTrue(self.studio.step())
        retrying = self.studio.get(job_id)
        self.assertEqual(retrying["status"], "retrying")
        self.assertIn("[redacted]", retrying["error"])
        self.assertNotIn(fake_key, self.studio.db.read_bytes().decode("utf-8", "ignore"))
        self.assertFalse(self.studio.step())
        self.assertEqual(self.client.put(f"/api/jobs/{job_id}/retry").json()["status"], "queued")

        interrupted = {None: job_id, "pause": self.create_job()["id"], "cancel": self.create_job()["id"]}
        with self.studio.connect() as db:
            for pending, identifier in interrupted.items():
                db.execute("UPDATE jobs SET status='running', request=?, active_stage='brief' WHERE id=?", (pending, identifier))
        restarted = main.Studio(self.runtime)
        restarted.recover()
        for pending, expected in [(None, "queued"), ("pause", "paused"), ("cancel", "cancelled")]:
            result = restarted.get(interrupted[pending])
            self.assertEqual(result["status"], expected)
            self.assertIsNone(result["pending_action"])

    def test_lifespan_worker_obeys_persisted_emergency_stop(self):
        app = main.create_app(self.runtime)
        self.client.put("/api/settings", json={"emergency_stop": True})
        ready = Event()
        with patch.object(main.production, "run_stage", side_effect=lambda *_: ready.set()):
            with TestClient(app) as client:
                created = client.post("/api/jobs", json={"title": "Emergency stop fixture"}).json()
                self.assertEqual(created["status"], "queued")
                self.assertFalse(ready.wait(1.2))
                self.assertEqual(client.get(f"/api/jobs/{created['id']}").json()["progress"], 0)
                self.assertEqual(client.put("/api/settings", json={"emergency_stop": False}).status_code, 200)
                self.assertTrue(ready.wait(5))

    def test_import_content_and_automation_ids_are_deduplicated(self):
        first_source = self.root / "first.mp4"
        second_source = self.root / "second.MP4"
        first_source.write_bytes(b"sample bytes")
        second_source.write_bytes(first_source.read_bytes())
        first = self.studio.enqueue({"title": "First"}, imported=first_source)
        second = self.studio.enqueue({"title": "Second"}, imported=second_source)
        self.assertEqual(first["id"], second["id"])
        self.assertEqual(len(list((self.runtime / "jobs").iterdir())), 1)
        self.assertEqual((self.runtime / "jobs" / first["id"] / "original.mp4").read_bytes(), b"sample bytes")
        first = self.studio.enqueue({"title": "First workflow job"}, idempotency_key="fixture-slot")
        second = self.studio.enqueue({"title": "Retry workflow job"}, idempotency_key="fixture-slot")
        self.assertEqual(first["id"], second["id"])
