import importlib.util
import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import Mock, patch

# Import a private copy even when another test has already imported utils.
image = Mock(MIME={"JPEG2000": "image/jp2", "PPM": "image/x-portable-anymap",
                   "PDF": "application/pdf", "MPEG": "video/mpeg"})
image.registered_extensions.return_value = {
    ".jp2": "JPEG2000", ".ppm": "PPM", ".pdf": "PDF", ".mpg": "MPEG",
}
with patch.dict(sys.modules, {
    "img2pdf": Mock(),
    "PIL": Mock(Image=image),
    "tqdm": Mock(tqdm=lambda items, **kwargs: items),
}):
    spec = importlib.util.find_spec("manga_downloader.utils")
    utils = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(utils)


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "manga"
        self.page = self.write("1/1/1.jpg")
        printer = patch.object(utils, "print", create=True)
        self.output = printer.start()
        self.addCleanup(printer.stop)

    def write(self, name):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(name.encode())
        return path

    def convert(self, fmt="cbz"):
        utils.convert_output_file(str(self.root.parent), self.root.name, fmt)

    def contents(self, volume="1"):
        with zipfile.ZipFile(self.root / f"{volume}.cbz") as archive:
            return [archive.read(entry).decode() for entry in archive.infolist()]

    def test_both_volume_layouts_and_sources(self):
        other = self.write("vol0/0/1.png")
        self.convert()
        self.assertEqual(self.contents(), ["1/1/1.jpg"])
        self.assertEqual(self.contents("vol0"), ["vol0/0/1.png"])
        self.assertEqual(self.page.read_bytes(), b"1/1/1.jpg")
        self.assertEqual(other.read_bytes(), b"vol0/0/1.png")

    def test_repeat_cbz(self):
        self.convert()
        self.write("1/1/2.jpg")
        self.convert()
        self.assertEqual(self.contents(), ["1/1/1.jpg", "1/1/2.jpg"])

    def test_repeat_pdf(self):
        second = self.write("1/2/1.jpg")
        with patch.object(utils.img2pdf, "convert", return_value=b"pdf") as convert:
            self.convert("pdf")
            self.convert("pdf")
            convert.assert_called_with([str(self.page), str(second)])
        self.assertEqual((self.root / "1.pdf").read_bytes(), b"pdf")

    def test_root_files(self):
        self.write("notes.txt")
        self.write("desktop.ini")
        self.convert()
        self.assertEqual(self.contents(), ["1/1/1.jpg"])

    def test_volume_files(self):
        self.write("1/Thumbs.db")
        self.write("1/2")
        self.convert()
        self.assertEqual(self.contents(), ["1/1/1.jpg"])

    def test_chapter_files_and_subdirectories(self):
        for name in ("Thumbs.db", "desktop.ini", "2.txt", "3.jpg/4.jpg"):
            self.write("1/1/" + name)
        self.convert()
        self.assertEqual(self.contents(), ["1/1/1.jpg"])

    def test_chapter_order(self):
        for chapter in ("10", "2", "1.5"):
            self.write(f"1/{chapter}/1.jpg")
        self.convert()
        self.assertEqual(self.contents(), [
            "1/1/1.jpg", "1/1.5/1.jpg", "1/2/1.jpg", "1/10/1.jpg",
        ])

    def test_page_order_and_extensions(self):
        for name in ("10.jpg", "2.jpg", "3.JPEG", "4.svg", "5.gif"):
            self.write("1/1/" + name)
        self.convert()
        self.assertEqual(self.contents(), [
            "1/1/1.jpg", "1/1/2.jpg", "1/1/3.JPEG", "1/1/4.svg",
            "1/1/5.gif", "1/1/10.jpg",
        ])

    def test_mangalib_image_extensions(self):
        for name in ("1.jp2", "2.PPM", "3.pdf", "4.mpg"):
            self.write("vol1/1/" + name)
        self.convert()
        self.assertEqual(self.contents("vol1"), ["vol1/1/1.jp2", "vol1/1/2.PPM"])

    def test_distinct_chapter_numbers_do_not_round_to_a_tie(self):
        self.write("1/01.0000000000000001/1.jpg")
        self.convert()
        self.assertEqual(self.contents(), ["1/1/1.jpg", "1/01.0000000000000001/1.jpg"])

    def test_unknown_chapters(self):
        for name in ("extra2", "NaN", "inf", "1e-999999999999999999999"):
            self.write(f"1/{name}/1.jpg")
        self.convert()
        self.assertEqual(self.contents(), ["1/1/1.jpg"])
        self.assertIn("extra2", str(self.output.call_args_list))

    def test_webp_page(self):
        page = self.write("1/1/2.webp")
        with patch.object(utils, "convert_webp_to_jpg", return_value=self.page) as convert:
            self.convert()
            convert.assert_called_once_with(str(page))

    def test_unknown_page(self):
        self.write("1/1/cover.jpg")
        self.convert()
        self.assertEqual(self.contents(), ["1/1/1.jpg"])
        self.assertIn("cover.jpg", str(self.output.call_args_list))

    def test_no_archive_without_pages(self):
        self.write("vol2/1/desktop.ini")
        (self.root / "empty").mkdir()
        self.convert()
        self.assertFalse((self.root / "empty.cbz").exists())
        self.assertFalse((self.root / "vol2.cbz").exists())

    def test_equal_numbers_use_filename_order(self):
        self.write("1/1.0/1.jpg")
        self.write("1/1/01.png")
        listdir = os.listdir
        with patch.object(os, "listdir", lambda path: sorted(listdir(path), reverse=True)):
            self.convert()
        self.assertEqual(self.contents(), ["1/1/01.png", "1/1/1.jpg", "1/1.0/1.jpg"])
