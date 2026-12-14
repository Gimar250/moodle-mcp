import importlib.util
import os
import tempfile
import unittest
from unittest import mock
from pathlib import Path
from urllib.parse import urlparse

from moodle_mcp import files
from moodle_mcp.server import mcp

if importlib.util.find_spec("httpx") is None:
    TestClient = None
else:
    from starlette.testclient import TestClient


@unittest.skipUnless(TestClient, "httpx is required for Starlette's TestClient")
class DownloadRouteTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        patcher = mock.patch.dict(
            os.environ,
            {
                "MOODLE_MCP_FILES_DIR": self._tmp.name,
                "MOODLE_MCP_FILE_SECRET": "test-secret",
                "MOODLE_MCP_PUBLIC_BASE": "https://mcp.test",
            },
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        self.client = TestClient(mcp.streamable_http_app())

    def test_serves_signed_url(self):
        stored = files.store([b"%PDF-1.4 test"], "tema.pdf", "application/pdf")
        url, _ = files.signed_url(stored.id)
        parsed = urlparse(url)
        response = self.client.get(f"{parsed.path}?{parsed.query}")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b"%PDF-1.4 test")
        self.assertEqual(response.headers["content-type"], "application/pdf")
        self.assertIn("tema.pdf", response.headers["content-disposition"])

    def test_serves_nested_key_with_spaces(self):
        folder = Path(self._tmp.name) / "sub dir"
        folder.mkdir()
        (folder / "Tema 1.pdf").write_bytes(b"%PDF nested")
        url, _ = files.signed_url("sub dir/Tema 1.pdf")
        parsed = urlparse(url)
        response = self.client.get(f"{parsed.path}?{parsed.query}")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b"%PDF nested")

    def test_rejects_bad_signature(self):
        stored = files.store([b"data"], "x.bin", "application/octet-stream")
        url, _ = files.signed_url(stored.id)
        parsed = urlparse(url)
        query = parsed.query.replace("sig=", "sig=0", 1)
        response = self.client.get(f"{parsed.path}?{query}")
        self.assertEqual(response.status_code, 404)


if __name__ == "__main__":
    unittest.main()
