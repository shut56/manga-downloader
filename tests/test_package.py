import runpy
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from manga_downloader import main
from manga_downloader.batch import downloader


class PackageTests(unittest.TestCase):
    def test_entry_point_only_runs_as_main(self):
        output = StringIO()
        with patch.object(main, "main") as start, redirect_stdout(output), redirect_stderr(output):
            runpy.run_module("manga_downloader.__main__")
            start.assert_not_called()
            runpy.run_module("manga_downloader", run_name="__main__")
            start.assert_called_once_with()
        self.assertEqual(output.getvalue(), "")

    def test_installed_package_does_not_search_site_packages(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            module = root / "Lib/site-packages/manga_downloader/batch/downloader.py"
            with (patch.object(downloader, "__file__", str(module)),
                  patch.object(downloader.sys, "frozen", False, create=True),
                  patch.object(Path, "cwd", return_value=root / "work")):
                self.assertEqual(downloader.queue_candidates(Path("queue.txt")),
                                 [root / "work/queue.txt"])

    def test_downloads_and_profile_follow_working_directory(self):
        with (tempfile.TemporaryDirectory() as tmp, patch("os.getcwd", return_value=tmp),
              patch.object(downloader.MangaDownGroup, "get_manga_data"),
              patch.object(downloader.MangaDownGroup, "get_chapter_links"),
              patch.object(downloader.MangaDown_MLib, "get_tok"),
              patch.object(downloader.MangaDown_MLib, "get_slug"),
              patch.object(downloader.MangaDown_MLib, "get_manga_data"),
              patch.object(downloader.MangaDown_MLib, "get_chapters")):
            group = downloader.MangaDownGroup("https://web.usagi.one/b", "web.usagi.one", "images",
                                              auto_start=False)
            lib = downloader.MangaDown_MLib("https://mangalib.me/a", "mangalib.me", "", "images",
                                            "", 1, auto_start=False)
            self.assertEqual(group.cwd, tmp)
            self.assertEqual(lib.my_cwd, tmp)
            self.assertEqual(Path(group.profile_path), Path(tmp) / "chrome_profile")
            self.assertEqual(list(Path(tmp).iterdir()), [])
