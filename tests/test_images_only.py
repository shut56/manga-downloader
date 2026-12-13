import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import Mock, patch

from manga_downloader import main
from manga_downloader import utils
from manga_downloader.batch import downloader as batch


class OutputModeTests(unittest.TestCase):
    def test_format_menu(self):
        with patch.object(main.questionary, "select") as select:
            select.return_value.ask.return_value = "PDF"
            self.assertEqual(main.ask_format(), "pdf")
            pdf, cbz, images = select.call_args.kwargs["choices"]
            self.assertEqual((pdf, cbz, images.title), ("PDF", "CBZ", "Только изображения"))
            select.return_value.ask.return_value = cbz
            self.assertEqual(main.ask_format(), "cbz")
            select.return_value.ask.return_value = images.value
            self.assertEqual(main.ask_format(), "images")

    def test_selection(self):
        for answer, expected in (("", "pdf"), ("2", "cbz"), ("3", "images")):
            with patch("builtins.input", return_value=answer):
                self.assertEqual(utils.selection(), expected)

    def download(self, domain, fmt, root):
        url = f"https://{domain}/manga/test"
        with (
            patch("os.getcwd", return_value=str(root)),
            patch("builtins.input", return_value=""),
            patch("requests.get") as get,
            patch("httplib2.Http") as http,
            patch("time.sleep"),
            patch.object(main, "ask_url", return_value=url),
            patch.object(main, "ask_format", return_value=fmt),
            patch.object(main, "clear"),
            patch.object(batch, "select_batch", return_value={url: {("1", "2")}}),
            patch.object(batch.MangaDownGroup, "init_driver") as driver,
        ):
            get.return_value.status_code = 200
            get.return_value.json.side_effect = [
                {"data": {"name": "Test"}},
                {"data": [{"volume": "1", "number": ch} for ch in ("1", "2")]},
                {"data": {"pages": [{"url": "https://example.org/page.webp"}]}},
            ]
            get.return_value.content = (
                b'<div class="py-1">Test</div><div class="chapters">'
                b'<a class="chapter-link" href="/test/1/1"></a>'
                b'<a class="chapter-link" href="/test/1/2"></a></div>'
            )
            driver.return_value.page_source = """<script>rm_h.readerInit(['https://example.org/','',"page.webp"])</script>"""
            driver.return_value.current_url = url
            http.return_value.request.return_value = (Mock(status=200), b"original webp")
            with redirect_stdout(StringIO()) as stdout, redirect_stderr(StringIO()) as stderr:
                main.run()
            http.return_value.request.assert_called_once()
            if domain in batch.GROUP_L:
                driver.return_value.quit.assert_called_once()
            return stdout.getvalue(), stderr.getvalue()

    def test_images_only(self):
        for domain in batch.M_LIB + batch.H_LIB + batch.GROUP_L:
            with self.subTest(domain=domain), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp) / "Test"
                root.mkdir()
                volume = "1" if domain in batch.GROUP_L else "vol1"
                archives = [root / f"{volume}.{ext}" for ext in ("pdf", "cbz")]
                for archive in archives:
                    archive.write_bytes(b"existing")
                with patch("manga_downloader.utils.build_pdf") as pdf, patch("manga_downloader.utils.build_cbz") as cbz, \
                        patch("manga_downloader.utils.fix_image") as fix, patch("manga_downloader.utils.convert_webp_to_jpg") as convert, \
                        patch("manga_downloader.utils.print", wraps=print) as output:
                    stdout, _ = self.download(domain, "images", root.parent)
                    output.assert_called_once_with("Скачивание изображений завершено.")
                    self.assertEqual(stdout.splitlines().count("Скачивание изображений завершено."), 1)
                    for action in (pdf, cbz, fix, convert):
                        action.assert_not_called()
                page = root / volume / "2" / "1.webp"
                self.assertEqual(page.read_bytes(), b"original webp")
                self.assertCountEqual(root.rglob("*"), [*archives, page.parent.parent, page.parent, page])
                for archive in archives:
                    self.assertEqual(archive.read_bytes(), b"existing")

    def test_archive_modes(self):
        for domain in batch.M_LIB + batch.H_LIB + batch.GROUP_L:
            for fmt in ("pdf", "cbz"):
                with self.subTest(domain=domain, fmt=fmt), tempfile.TemporaryDirectory() as tmp, \
                        patch("manga_downloader.utils.build_pdf") as pdf, patch("manga_downloader.utils.build_cbz") as cbz:
                    self.download(domain, fmt, Path(tmp))
                    self.assertEqual(pdf.call_count, int(fmt == "pdf"))
                    self.assertEqual(cbz.call_count, int(fmt == "cbz"))
