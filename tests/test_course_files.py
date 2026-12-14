import unittest
from unittest import mock

from moodle_mcp import api
from moodle_mcp.moodle import MoodleAPIError

SECTIONS = [
    {
        "name": "General",
        "section": 0,
        "visible": 1,
        "uservisible": True,
        "modules": [
            {
                "id": 1,
                "name": "Tema 1",
                "modname": "resource",
                "url": None,
                "contents": [
                    {"type": "file", "filename": "a.pdf", "fileurl": "https://moodle/a"},
                    {"type": "url", "filename": "link", "fileurl": "https://moodle/x"},
                ],
            },
            {
                "id": 2,
                "name": "Tema 2",
                "modname": "resource",
                "url": None,
                "contents": [
                    {"type": "file", "filename": "a-dup.pdf", "fileurl": "https://moodle/a"},
                    {"type": "file", "filename": "b.pdf", "fileurl": "https://moodle/b"},
                    {"type": "file", "filename": "no-url.pdf"},
                ],
            },
        ],
    }
]


def fake_course_file(fileurl, dest_filename=None):
    if fileurl == "https://moodle/b":
        raise MoodleAPIError("network_error", "boom", "get_course_file")
    return {
        "filename": dest_filename or fileurl.rsplit("/", 1)[-1],
        "size_bytes": 1,
        "content_type": "application/pdf",
        "download_path": fileurl.rsplit("/", 1)[-1],
        "download_url": f"https://mcp/files/{fileurl.rsplit('/', 1)[-1]}",
        "expires_at": 1,
    }


class CourseFilesTest(unittest.TestCase):
    def setUp(self):
        patches = [
            mock.patch.object(api, "get_course_content", return_value=SECTIONS),
            mock.patch.object(api, "get_course_file", side_effect=fake_course_file),
        ]
        self.content, self.download = [p.start() for p in patches]
        for p in patches:
            self.addCleanup(p.stop)

    def test_deduplicates_and_skips_non_files(self):
        result = api.get_course_files(7, max_files=10)
        urls = [call.args[0] for call in self.download.call_args_list]
        self.assertEqual(urls, ["https://moodle/a", "https://moodle/b"])
        self.assertEqual([f["filename"] for f in result["files"]], ["a.pdf"])
        self.assertEqual(result["failed"][0]["filename"], "b.pdf")
        self.assertEqual(result["skipped"], 0)

    def test_max_files_caps_downloads(self):
        result = api.get_course_files(7, max_files=1)
        self.assertEqual(len(result["files"]), 1)
        self.assertEqual(result["skipped"], 1)
        self.assertEqual(self.download.call_count, 1)

    def test_rejects_invalid_max_files(self):
        with self.assertRaises(ValueError):
            api.get_course_files(7, max_files=0)


if __name__ == "__main__":
    unittest.main()
