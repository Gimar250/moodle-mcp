import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlparse

from moodle_mcp import files


class FileStoreTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        patcher = mock.patch.dict(
            os.environ,
            {
                "MOODLE_MCP_FILES_DIR": self._tmp.name,
                "MOODLE_MCP_FILE_SECRET": "test-secret",
                "MOODLE_MCP_PUBLIC_BASE": "https://mcp.test/moodle",
                "MOODLE_MCP_FILE_TTL_SECONDS": "60",
            },
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def _stored(self):
        return files.store([b"hello ", b"world"], "Tema 1.pdf", "application/pdf")

    @staticmethod
    def _query(url):
        return {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}

    def test_store_and_resolve_roundtrip(self):
        stored = self._stored()
        self.assertEqual(stored.size_bytes, 11)
        url, expires_at = files.signed_url(stored.id)
        self.assertTrue(url.startswith("https://mcp.test/moodle/files/"))
        query = self._query(url)
        self.assertEqual(int(query["exp"]), expires_at)
        resolved = files.resolve(stored.id, expires_at, query["sig"])
        self.assertIsNotNone(resolved)
        self.assertEqual(resolved.filename, "Tema 1.pdf")
        self.assertEqual(resolved.content_type, "application/pdf")
        self.assertEqual(resolved.path.read_bytes(), b"hello world")

    def test_rejects_bad_signature(self):
        stored = self._stored()
        _, expires_at = files.signed_url(stored.id)
        self.assertIsNone(files.resolve(stored.id, expires_at, "0" * 64))

    def test_rejects_expired_link(self):
        stored = self._stored()
        url, _ = files.signed_url(stored.id, ttl=-1)
        query = self._query(url)
        self.assertIsNone(files.resolve(stored.id, int(query["exp"]), query["sig"]))

    def test_rejects_tampered_id(self):
        stored = self._stored()
        url, expires_at = files.signed_url(stored.id)
        sig = self._query(url)["sig"]
        other = "f" * 32 if stored.id != "f" * 32 else "e" * 32
        self.assertIsNone(files.resolve(other, expires_at, sig))

    def test_rejects_path_traversal_id(self):
        key = "../../etc/passwd"
        url, expires_at = files.signed_url(key)
        sig = self._query(url)["sig"]
        self.assertIsNone(files.resolve(key, expires_at, sig))

    def test_serves_files_left_by_other_mcp_servers(self):
        folder = Path(self._tmp.name)
        (folder / "examen").mkdir()
        target = folder / "examen" / "Tema 1.pdf"
        target.write_bytes(b"%PDF-1.4 otro")
        info = files.describe("examen/Tema 1.pdf")
        self.assertEqual(info.filename, "Tema 1.pdf")
        self.assertEqual(info.content_type, "application/pdf")
        url, expires_at = files.signed_url("examen/Tema 1.pdf")
        self.assertIn("examen/Tema%201.pdf", url)
        resolved = files.resolve("examen/Tema 1.pdf", expires_at, self._query(url)["sig"])
        self.assertEqual(resolved.path, target)

    def test_sweep_removes_expired_files(self):
        stored = self._stored()
        folder = Path(self._tmp.name)
        old = time.time() - 3600
        os.utime(folder / stored.id, (old, old))
        files.sweep()
        self.assertFalse((folder / stored.id).exists())
        self.assertEqual(list((folder / ".meta").glob("*.json")), [])

    def test_list_and_delete(self):
        stored = self._stored()
        folder = Path(self._tmp.name)
        (folder / "left-by-drive.pdf").write_bytes(b"x")

        paths = {entry["path"] for entry in files.list_files()}
        self.assertEqual(paths, {stored.id, "left-by-drive.pdf"})

        self.assertTrue(files.delete("left-by-drive.pdf"))
        self.assertFalse((folder / "left-by-drive.pdf").exists())

        self.assertTrue(files.delete(stored.id))
        self.assertFalse((folder / stored.id).exists())
        self.assertEqual(list((folder / ".meta").glob("*.json")), [])

    def test_delete_refuses_traversal_and_metadata(self):
        self._stored()
        meta = next((Path(self._tmp.name) / ".meta").glob("*.json"))
        self.assertFalse(files.delete("../../etc/passwd"))
        self.assertFalse(files.delete(f".meta/{meta.name}"))
        self.assertTrue(meta.exists())

    def test_store_enforces_size_limit(self):
        with mock.patch.dict(os.environ, {"MOODLE_MCP_MAX_FILE_BYTES": "4"}):
            with self.assertRaises(ValueError):
                files.store([b"12345"], "big.bin", "application/octet-stream")
        self.assertEqual(list(Path(self._tmp.name).glob(".*.part")), [])


if __name__ == "__main__":
    unittest.main()
