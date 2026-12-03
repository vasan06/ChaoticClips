"""Integration checks for local export, including caption fonts on Windows."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

try:
    from fastapi.testclient import TestClient
    from app import app
except ImportError:
    TestClient = None


@unittest.skipUnless(TestClient and shutil.which("ffmpeg") and shutil.which("ffprobe"),
                     "Install dev requirements and FFmpeg for integration tests")
class ExportIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.source = Path(self.temp.name) / "sample.mp4"
        subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
             "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=10",
             "-t", "2", "-c:v", "mpeg4", str(self.source)],
            check=True, capture_output=True, timeout=30)
        self.client = TestClient(app)
        self.client.__enter__()
        with self.source.open("rb") as handle:
            response = self.client.post("/api/source", files={
                "file": ("sample.mp4", handle, "video/mp4")})
        self.assertEqual(response.status_code, 200, response.text)
        self.source_id = response.json()["source_id"]

    def tearDown(self):
        self.client.delete("/api/source/" + self.source_id)
        self.client.__exit__(None, None, None)
        self.temp.cleanup()

    def test_720p_vertical_export_with_caption(self):
        response = self.client.post("/api/export", json={
            "source_id": self.source_id, "start": 0.25, "end": 1.25,
            "max_seconds": 45, "quality": 720, "crop": "crop",
            "burn_caption": True, "caption": "Example caption",
            "name": "clip"})
        self.assertEqual(response.status_code, 200, response.text[:300])
        self.assertEqual(response.headers["content-type"], "video/mp4")
        self.assertGreater(len(response.content), 5000)
        output = Path(self.temp.name) / "out.mp4"
        output.write_bytes(response.content)
        result = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "v:0",
             "-show_entries", "stream=width,height",
             "-of", "csv=p=0", str(output)],
            capture_output=True, text=True, check=True, timeout=20)
        self.assertEqual(result.stdout.strip(), "720,1280")

    def test_batch_zip_contains_only_final_mp4_clips(self):
        import io
        import zipfile
        clips = [{
            "source_id": self.source_id, "start": 0, "end": 0.6,
            "max_seconds": 45, "quality": 720, "crop": "pad",
            "name": f"highlight-{i}"
        } for i in (1, 2)]
        response = self.client.post("/api/export/batch", json={
            "source_id": self.source_id, "clips": clips})
        self.assertEqual(response.status_code, 200, response.text[:300])
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            self.assertEqual(archive.namelist(), [
                "01-highlight-1.mp4", "02-highlight-2.mp4"])
            self.assertTrue(all(archive.getinfo(name).file_size > 1000
                                for name in archive.namelist()))

    def test_reject_clip_longer_than_limit(self):
        response = self.client.post("/api/export", json={
            "source_id": self.source_id, "start": 0, "end": 1.5,
            "max_seconds": 1, "quality": 720})
        self.assertEqual(response.status_code, 422)
