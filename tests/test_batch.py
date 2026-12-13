import runpy
import tempfile
import unittest
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import ANY, Mock, patch
from zipfile import ZipFile

from prompt_toolkit.application import create_app_session
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput

import httplib2
from manga_downloader.batch import selection as batch_selection
from manga_downloader import utils
from manga_downloader import main
from manga_downloader.batch import downloader as batch
from manga_downloader.exceptions import BrowserUnavailable


LIB = "https://mangalib.me/ru/manga/a?lang=ru&x=1"
GROUP = "https://web.usagi.one/b"
OTHER = "https://hentailib.me/manga/c"


class SelectionTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(redirect_stdout(StringIO()))
        stack.enter_context(redirect_stderr(StringIO()))
        self.items = {
            url: SimpleNamespace(title="Одинаковое название", index=index,
                                 volumes={"1": ["1", "2"], "2": ["1"]})
            for index, url in enumerate((LIB, OTHER), 1)
        }
        self.tree = batch_selection.ChapterSelection(self.items, 2)
        self.all_chapters = {("1", "1"), ("1", "2"), ("2", "1")}

    def test_select_all_is_scoped_to_url(self):
        tree = self.tree
        tree.toggle((OTHER, "1", "1"))
        tree.toggle((LIB, None, None))
        self.assertEqual(tree.result(), {LIB: self.all_chapters, OTHER: {("1", "1")}})
        for vol in ("1", "2"):
            self.assertIn((LIB, vol, None), tree.checked)
            self.assertNotIn((OTHER, vol, None), tree.checked)
        tree.toggle((LIB, None, None))
        self.assertEqual(tree.checked, {(OTHER, "1", "1")})

    def test_volume_and_chapter_synchronization(self):
        tree = self.tree
        tree.toggle((OTHER, None, None))
        tree.toggle((LIB, "1", None))
        self.assertEqual(tree.result()[LIB], {("1", "1"), ("1", "2")})
        self.assertNotIn((LIB, None, None), tree.checked)
        tree.toggle((LIB, "1", None))
        self.assertFalse(tree.result()[LIB])
        for vol, ch in self.all_chapters:
            tree.toggle((LIB, vol, ch))
        self.assertIn((LIB, None, None), tree.checked)
        self.assertIn((LIB, "1", None), tree.checked)
        tree.toggle((LIB, "1", "1"))
        self.assertNotIn((LIB, None, None), tree.checked)
        self.assertNotIn((LIB, "1", None), tree.checked)
        self.assertIn((LIB, "2", None), tree.checked)
        self.assertEqual(tree.result(), {LIB: {("1", "2"), ("2", "1")}, OTHER: self.all_chapters})

    def interact(self, keys):
        with create_pipe_input() as pipe, create_app_session(input=pipe, output=DummyOutput()):
            pipe.send_text(keys)
            return batch_selection.select_batch(self.items, len(self.items), main.custom_style)

    def test_collapsed_headers_and_counters(self):
        tree = self.tree
        control = batch_selection.ChapterControl(tree)
        self.assertEqual(len(tree.choices), 6)
        self.assertEqual(tree.current, (LIB,))
        self.assertTrue(control.line(0)[-1][1].startswith("[+] "))
        self.assertIn("(0/3)", control.line(0)[-1][1])
        tree.move(1)
        tree.toggle(tree.current)
        self.assertIn("(3/3)", control.line(0)[-1][1])
        self.assertIn("(0/3)", control.line(tree.starts[(OTHER,)])[-1][1])
        tree.expand()
        self.assertTrue(control.line(0)[-1][1].startswith("[-] "))
        tree.move(1)
        tree.expand()
        tree.move(1)
        tree.toggle(tree.current)
        self.assertIn("(1/3)", control.line(0)[-1][1])
        tree.move(1)
        tree.toggle(tree.current)
        tree.collapse()
        tree.collapse()
        tree.collapse()
        self.assertIn("(2/3)", control.line(0)[-1][1])
        self.assertEqual(tree.current, (LIB,))
        tree.expand()
        self.assertIn((LIB, "1", "1"), tree.checked)
        self.assertNotIn((LIB, "1", "2"), tree.checked)
        self.assertIn((LIB, "2", None), tree.checked)

    def test_single_title_opens_with_collapsed_volumes(self):
        tree = batch_selection.ChapterSelection({LIB: self.items[LIB]}, 1)
        self.assertEqual(tree.expanded, {(LIB,)})
        self.assertEqual(tree.current, (LIB,))
        self.assertEqual([row.value for row in tree.choices[3:]], [(LIB, "1"), (LIB, "2")])
        tree.collapse()
        self.assertEqual(len(tree.choices), 3)
        tree.expand()
        tree.move(1)
        tree.move(1)
        tree.toggle(tree.current)
        control = batch_selection.ChapterControl(tree)
        self.assertIn("[-] (2/3)", control.line(0)[-1][1])
        self.assertIn("[+] (2/2)", control.line(tree.cursor)[-1][1])
        self.assertNotIn("[1/1]", control.line(0)[-1][1])

    def test_independent_expansion_and_cursor(self):
        tree = self.tree
        tree.expand()
        tree.move(-1)
        self.assertEqual(tree.current, (OTHER, None, None))
        tree.expand()
        tree.move(1)
        self.assertEqual(tree.current, (OTHER, "1"))
        tree.expand()
        tree.move(1)
        self.assertEqual(tree.current, (OTHER, "1", None))
        tree.collapse()
        self.assertEqual(tree.current, (OTHER, "1"))
        tree.collapse()
        tree.collapse()
        self.assertEqual(tree.current, (OTHER,))
        self.assertEqual(tree.expanded, {(LIB,)})
        tree.move(-1)
        self.assertEqual(tree.current, (LIB, "2"))
        tree.expand()
        tree.move(1)
        tree.move(1)
        tree.move(1)
        tree.move(-1)
        self.assertEqual(tree.current, (LIB, "2", "1"))
        tree.collapse()
        tree.collapse()
        tree.collapse()
        self.assertEqual(tree.cursor, 0)
        tree.move(-1)
        self.assertEqual(tree.current, (OTHER, None, None))
        tree.move(1)
        self.assertEqual(tree.current, (LIB,))

    def test_volume_headers_skip_hidden_rows_and_keep_siblings_open(self):
        tree = self.tree
        control = batch_selection.ChapterControl(tree)
        tree.expand()
        self.assertEqual(tree.expanded, {(LIB,)})
        self.assertEqual([row.value for row in tree.choices[3:5]], [(LIB, "1"), (LIB, "2")])
        self.assertEqual(tree.starts[(OTHER,)], 5)
        tree.move(1)
        tree.move(1)
        tree.toggle(tree.current)
        self.assertIn((LIB, "1", None), tree.checked)
        tree.toggle(tree.current)
        self.assertFalse(tree.checked)
        self.assertEqual(control.line(tree.cursor)[-1][1].strip(), "[+] (0/2) Том 1")
        tree.move(1)
        self.assertEqual(tree.current, (LIB, "2"))
        tree.expand()
        tree.move(-1)
        tree.expand()
        self.assertEqual(tree.expanded, {(LIB,), (LIB, "1"), (LIB, "2")})
        tree.move(1)
        self.assertEqual(tree.choices[tree.cursor].title, "Выбрать все главы")
        tree.toggle(tree.current)
        tree.collapse()
        self.assertEqual(tree.current, (LIB, "1"))
        self.assertEqual(control.line(tree.cursor)[-1][1].strip(), "[+] (2/2) Том 1")
        tree.move(1)
        self.assertEqual(control.line(tree.cursor)[-1][1].strip(), "[-] (0/1) Том 2")
        tree.move(1)
        self.assertEqual(tree.current, (LIB, "2", None))
        tree.toggle(tree.current)
        self.assertIn((LIB, None, None), tree.checked)
        self.assertIn("(3/3)", control.line(0)[-1][1])
        tree.toggle(tree.current)
        self.assertNotIn((LIB, None, None), tree.checked)
        self.assertIn("(2/3)", control.line(0)[-1][1])
        self.assertEqual(tree.result(), {LIB: {("1", "1"), ("1", "2")}, OTHER: set()})

    def test_volume_header_toggles_all_without_moving_or_changing_expansion(self):
        for expanded in (False, True):
            for initial in (0, 1, 2):
                with self.subTest(expanded=expanded, initial=initial):
                    tree = batch_selection.ChapterSelection(self.items, 2)
                    tree.toggle((OTHER, "1", "1"))
                    tree.toggle((LIB, "2", "1"))
                    for chapter in ("1", "2")[:initial]:
                        tree.toggle((LIB, "1", chapter))
                    tree.expand()
                    tree.move(1)
                    tree.move(1)
                    if expanded:
                        tree.expand()
                    cursor, groups = tree.cursor, tree.expanded.copy()
                    tree.toggle(tree.current)

                    selected = initial < 2
                    self.assertEqual(tree.cursor, cursor)
                    self.assertEqual(tree.current, (LIB, "1"))
                    self.assertEqual(tree.expanded, groups)
                    self.assertEqual((LIB, "1", None) in tree.checked, selected)
                    self.assertEqual((LIB, None, None) in tree.checked, selected)
                    self.assertEqual(tree.result(), {
                        LIB: self.all_chapters if selected else {("2", "1")},
                        OTHER: {("1", "1")},
                    })
                    control = batch_selection.ChapterControl(tree)
                    self.assertIn("(2/2)" if selected else "(0/2)", control.line(cursor)[-1][1])
                    self.assertIn("(3/3)" if selected else "(1/3)", control.line(0)[-1][1])

    def test_space_on_volume_header_and_select_all_share_state(self):
        down, right = "\x1b[B", "\x1b[C"
        header = right + down * 2
        self.assertEqual(self.interact(header + " \r"),
                         {LIB: {("1", "1"), ("1", "2")}, OTHER: set()})
        self.assertEqual(self.interact(header + right + " " + down + " \r"),
                         {LIB: set(), OTHER: set()})

    def test_reopening_manga_restores_expanded_volumes_and_selection(self):
        tree = self.tree
        tree.expand()
        tree.move(1)
        tree.move(1)
        tree.expand()
        tree.move(1)
        tree.move(1)
        tree.toggle(tree.current)
        tree.move(1)
        tree.move(1)
        self.assertEqual(tree.current, (LIB, "2"))
        tree.expand()
        while tree.cursor:
            tree.move(-1)
        tree.collapse()
        self.assertEqual(len(tree.choices), 6)
        self.assertEqual(tree.result()[LIB], {("1", "1")})
        tree.expand()
        self.assertEqual(tree.expanded, {(LIB,), (LIB, "1"), (LIB, "2")})
        self.assertIn("(1/2)", batch_selection.ChapterControl(tree).line(3)[-1][1])
        self.assertIn((LIB, "1", "1"), tree.checked)
        self.assertNotIn((LIB, "1", None), tree.checked)
        self.assertIn((LIB, "2", "1"), [row.value for row in tree.choices])

    def test_identical_volumes_across_titles_are_independent(self):
        down, right, left, up = "\x1b[B", "\x1b[C", "\x1b[D", "\x1b[A"
        first = right + down * 2 + right + down + " " + up * 3 + left
        second = down * 2 + right + down * 2 + right + down * 2 + " " + left
        self.assertEqual(self.interact(first + second + "\r"),
                         {LIB: {("1", "1"), ("1", "2")}, OTHER: {("1", "1")}})

    def test_many_volumes_interactive_navigation(self):
        self.items = {
            url: SimpleNamespace(title="Манга", index=index,
                                 volumes={str(v): [str(i) for i in range(1, 101)]
                                          for v in range(1, 101)})
            for index, url in enumerate((LIB, GROUP, OTHER), 1)
        }
        down, right, left = "\x1b[B", "\x1b[C", "\x1b[D"
        last_volume = right + down * 101 + right
        one = last_volume + down * 101 + " " + left + down
        whole = last_volume + down + " " + left + down
        last = right + down * 2 + right + down * 2 + " " + left * 3
        self.assertEqual(self.interact(one + whole + last + "\r"),
                         {LIB: {("100", "100")}, GROUP: {("100", str(i)) for i in range(1, 101)},
                          OTHER: {("1", "1")}})

    def test_large_interactive_queue_includes_hidden_chapters(self):
        self.items = {
            url: SimpleNamespace(title="Манга", index=index,
                                 volumes={"1": [str(i) for i in range(1, 1001)]})
            for index, url in enumerate((LIB, GROUP, OTHER), 1)
        }
        down, right, left = "\x1b[B", "\x1b[C", "\x1b[D"
        first = right + down * 2 + right + down * 2 + " " + left * 3
        second = down * 3 + " "
        third = down + right + down * 2 + right + down * 1001 + " " + left * 3
        self.assertEqual(self.interact(first + second + third + "\r"),
                         {LIB: {("1", "1")}, GROUP: {("1", str(i)) for i in range(1, 1001)},
                          OTHER: {("1", "1000")}})

    def test_interactive_selection(self):
        labels = [choice.title for choice in self.tree.choices]
        self.assertEqual(labels.count("Выбрать все"), 2)
        for url, item in self.items.items():
            pos = self.tree.starts[(url,)]
            self.assertIn(f"[{item.index}/2] {item.title}", labels[pos])
            self.assertEqual(labels[pos + 1:pos + 3], [url, "Выбрать все"])
        down, right, left = "\x1b[B", "\x1b[C", "\x1b[D"
        self.assertEqual(self.interact(" " + down * 2 + right + down * 2 + right + down * 2 + " " + left * 2 + " \r"),
                         {LIB: set(), OTHER: {("1", "1")}})
        self.assertEqual(self.interact("ai" + right + down * 2 + right + down + " \r"),
                         {LIB: {("1", "1"), ("1", "2")}, OTHER: set()})
        for cancel in ("\x03", "\x11"):
            with self.assertRaises(KeyboardInterrupt):
                self.interact(down + " " + cancel + "\r")


class QueueTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.path = self.root / "Моя очередь.TXT"
        stack.enter_context(patch("httplib2.FileCache"))
        self.out = stack.enter_context(redirect_stdout(StringIO()))
        self.err = stack.enter_context(redirect_stderr(StringIO()))
        self.fmt = Mock(return_value="images")
        self.token = Mock(return_value="dummy-secret")
        self.select = stack.enter_context(patch.object(batch, "select_batch", side_effect=self.select_all))

    @staticmethod
    def select_all(prepared, total, style):
        return {url: {(vol, ch) for vol, chapters in op.volumes.items() for ch in chapters}
                for url, op in prepared.items()}

    @staticmethod
    def stub_metadata(op, url, host, fmt):
        op.title = "Test"
        op.volumes = {"1": ["2"]}
        op.request = (url, host, fmt)

    def queue(self, *lines):
        self.path.write_text("\n".join(lines), encoding="utf-8")
        return batch.run_queue(self.path, self.fmt, self.token)

    def test_prompt(self):
        with patch.object(main.questionary, "text") as prompt:
            prompt.return_value.ask.return_value = LIB
            self.assertEqual(main.ask_url(), LIB)
            validate = prompt.call_args.kwargs["validate"]
            for value in (LIB, GROUP, str(self.path), '"Моя очередь.txt"', "'dir/a.txt'"):
                self.assertIs(validate(value), True)
            self.assertIsNot(validate("https://unsupported.invalid/a.txt"), True)
            self.assertEqual(batch.queue_path(f' "{self.path}" '), self.path)
            self.assertEqual(batch.queue_path("'dir/a.txt'"), Path("dir/a.txt"))
            self.assertIsNone(batch.queue_path(LIB + ".txt"))

    def test_relative_queue_search_order(self):
        work = self.root / "Рабочая папка"
        work.mkdir()
        for frozen in (False, True):
            folder = self.root / ("EXE" if frozen else "Python")
            folder.mkdir()
            name = Path("списки") / f"Моя очередь {frozen}.txt"
            fallback = folder / name
            local = work / name
            fallback.parent.mkdir()
            local.parent.mkdir(exist_ok=True)
            fallback.write_text(LIB, encoding="utf-8")
            with (self.subTest(frozen=frozen), patch.object(Path, "cwd", return_value=work),
                  patch.object(batch.sys, "frozen", frozen, create=True),
                  patch.object(batch.sys, "executable", str(self.root / "EXE/app.exe")),
                  patch.object(batch, "__file__", str(self.root / "Python/src/manga_downloader/batch/downloader.py")),
                  patch.object(batch.Operation, "prepare", autospec=True, side_effect=self.stub_metadata) as prepare,
                  patch.object(batch.Operation, "download") as download):
                path = batch.queue_path(f'"{name}"')
                self.assertTrue(batch.run_queue(path, self.fmt, self.token))
                prepare.assert_called_once_with(ANY, LIB, "mangalib.me", "images")
                download.assert_called_once_with({("1", "2")})
                self.assertIn(f"Файл очереди: {fallback}", self.out.getvalue())

                local.write_text(GROUP, encoding="utf-8")
                prepare.reset_mock()
                download.reset_mock()
                self.assertTrue(batch.run_queue(path, self.fmt, self.token))
                prepare.assert_called_once_with(ANY, GROUP, "web.usagi.one", "images")
                download.assert_called_once_with({("1", "2")})
                self.assertIn(f"Файл очереди: {local}", self.out.getvalue())
                self.assertEqual(batch.queue_candidates(fallback), [fallback])

    def test_only_missing_file_triggers_fallback(self):
        work = self.root / "work"
        work.mkdir()
        name = Path("manga.txt")
        with (patch.object(Path, "cwd", return_value=work),
              patch.object(batch.sys, "frozen", True, create=True),
              patch.object(batch.sys, "executable", str(self.root / "app.exe"))):
            self.assertFalse(batch.run_queue(name, self.fmt, self.token))
            self.assertIn("TXT-файл не найден", self.out.getvalue())
            self.assertNotIn("UTF-8", self.out.getvalue())
            self.assertIn(str(work / name), self.out.getvalue())
            self.assertIn(str(self.root / name), self.out.getvalue())

            (self.root / name).write_text(LIB, encoding="utf-8")
            self.fmt.return_value = None
            self.assertTrue(batch.run_queue(name, self.fmt, self.token))
            self.assertEqual((self.root / "manga_retry.txt").read_text(encoding="utf-8"), LIB + "\n")
            self.fmt.reset_mock()

            (work / name).write_bytes(b"\xff")
            self.assertFalse(batch.run_queue(name, self.fmt, self.token))
            self.assertIn(f"Неверная кодировка TXT-файла: {work / name}", self.out.getvalue())
            with patch.object(batch, "read_queue", side_effect=PermissionError("denied")) as read:
                self.assertFalse(batch.run_queue(name, self.fmt, self.token))
                read.assert_called_once_with(work / name)
            self.fmt.assert_not_called()

    def test_parse(self):
        for encoding in ("utf-8", "utf-8-sig"):
            data = f"  # comment\n\n  {LIB} \ninvalid\n{GROUP}\n{LIB}\n{LIB}&y=2".encode(encoding)
            self.path.write_bytes(data)
            urls, invalid = batch.read_queue(self.path)
            self.assertEqual(list(urls), [LIB, GROUP, LIB + "&y=2"])
            self.assertEqual(invalid, [4])
            self.assertEqual(self.path.read_bytes(), data)

    def test_url_and_txt_normalize_to_same_queue(self):
        self.path.write_text(f"# comment\n{LIB}\n{LIB}\n", encoding="utf-8")
        urls = {LIB: "mangalib.me"}
        self.assertEqual(batch.load_queue(f" {LIB} "), (urls, [], None))
        self.assertEqual(batch.load_queue(f'"{self.path}"'), (urls, [], self.path))
        self.assertFalse(batch.run_queue(LIB + "&token=private", self.fmt, self.token))
        self.fmt.assert_not_called()
        self.assertNotIn("private", self.out.getvalue())

    def test_url_and_txt_share_interactive_selection_and_download(self):
        self.path.write_text(GROUP, encoding="utf-8")
        self.select.side_effect = batch_selection.select_batch
        down, right, left = "\x1b[B", "\x1b[C", "\x1b[D"
        both = {("1", "1"), ("1", "2")}
        for source in (GROUP, str(self.path)):
            for keys, expected in ((down + " ", both), (down * 2 + " ", both),
                                   (down * 2 + right + down + " ", both),
                                   (down * 2 + right + down * 2 + " " + left, {("1", "1")})):
                with (self.subTest(source=source, keys=keys), create_pipe_input() as pipe,
                      create_app_session(input=pipe, output=DummyOutput()),
                      patch.object(main, "ask_url", return_value=source),
                      patch.object(main, "ask_format", self.fmt), patch.object(main, "clear"),
                      patch.object(batch, "MangaDownGroup") as group):
                    loader = group.return_value
                    loader.manga_name = "Test"
                    loader.links = ["/b/1/1", "/b/1/2"]
                    pipe.send_text(keys + "\r")
                    main.run()
                    operation = group.call_args.kwargs["batch"]
                    self.assertIs(self.select.call_args.args[0][GROUP], operation)
                    self.assertEqual(self.select.call_args.args[1], 1)
                    loader.start.assert_called_once()
                    self.assertEqual({operation.group_chapter(link) for link in loader.links}, expected)
        self.assertNotIn("[1/1]", self.out.getvalue())
        self.assertNotIn("Пакетное скачивание", self.out.getvalue())
        self.assertEqual(list(self.root.iterdir()), [self.path])

    def test_direct_url_retry_on_cancel_and_failure(self):
        existing = self.root / "manga_retry.txt"
        existing.write_bytes(b"keep")
        with (patch.object(Path, "cwd", return_value=self.root),
              patch.object(batch.Operation, "prepare", autospec=True, side_effect=self.stub_metadata),
              patch.object(batch.Operation, "download", side_effect=ValueError("dummy-secret")) as download):
            self.select.side_effect = [KeyboardInterrupt, {LIB: {("1", "2")}}, {LIB: set()}]
            for _ in range(3):
                self.assertTrue(batch.run_queue(LIB, self.fmt, self.token))
            download.assert_called_once_with({("1", "2")})
        self.assertNotIn("dummy-secret", self.out.getvalue())
        self.assertEqual(existing.read_bytes(), b"keep")
        for index in (2, 3):
            self.assertEqual((self.root / f"manga_retry_{index}.txt").read_text(encoding="utf-8"), LIB + "\n")
        self.assertEqual(len(list(self.root.iterdir())), 3)

    def test_invalid(self):
        for url in ("ftp://mangalib.me/a", "//mangalib.me/a", "https://mangalib.me/",
                    "https://mangalib.me.example.org/a", "https://evil.org//mangalib.me/a",
                    "https://u:p@mangalib.me/a", "http://[", LIB + " x",
                    LIB + "&access_token=secret", GROUP + "?cookie=secret"):
            self.assertIsNone(batch.domain_of(url), url)
        self.assertFalse(self.queue("", "# test", "bad"))
        self.assertFalse(self.queue())
        self.fmt.assert_not_called()

    def test_read_errors_and_reprompt(self):
        self.assertFalse(batch.run_queue(self.path, self.fmt, self.token))
        self.path.write_bytes(b"\xff")
        self.assertFalse(batch.run_queue(self.path, self.fmt, self.token))
        with patch.object(Path, "open", side_effect=PermissionError("denied")):
            self.assertFalse(batch.run_queue(self.path, self.fmt, self.token))
        self.fmt.assert_not_called()
        with (patch.object(main, "ask_url", side_effect=[str(self.path), LIB]),
              patch.object(main, "ask_format", return_value="pdf"),
              patch.object(main, "ask_token", self.token), patch.object(main, "clear"),
              patch.object(batch, "MangaDown_MLib") as loader):
            loader.return_value.manga_name = "Test"
            loader.return_value.volumes = {"1": ["2"]}
            main.run()
            loader.assert_called_once_with(LIB, "mangalib.me", batch.IMG_URLS[0], "pdf",
                                           "https://api.cdnlibs.org/api/manga", "1",
                                           auto_start=False, batch=ANY)
            self.assertEqual(loader.call_args.kwargs["batch"].token, self.token.return_value)
            loader.return_value.start.assert_called_once()

    def test_mixed_order_and_prompts(self):
        urls = [f"https://{host}/manga/a" for host in batch.M_LIB + batch.GROUP_L + batch.H_LIB]
        self.path.write_text("\n".join(urls), encoding="utf-8")
        events = []
        with (patch.object(main, "ask_url", return_value=f'"{self.path}"'),
              patch.object(main, "clear"), patch.object(main, "ask_format", self.fmt),
              patch.object(main, "ask_token", side_effect=["lib", "other"]) as token,
              patch("questionary.checkbox") as select,
              patch.object(main, "ask_continue") as again,
              patch.object(batch.Operation, "prepare", autospec=True, side_effect=self.stub_metadata),
              patch.object(batch.Operation, "download", autospec=True) as download):
            download.side_effect = lambda op, selected: events.append((op.request[0], op.token, op.request[2]))
            main.run()
            select.assert_not_called()
            again.assert_not_called()
            self.fmt.assert_called_once()
            self.assertEqual(token.call_count, 2)
        self.assertEqual(events, list(zip(urls, ["lib", "lib", "", "", "", "other"], ["images"] * 6)))
        self.assertEqual(list(self.root.iterdir()), [self.path])
        self.assertIn("Обработано: 6 из 6", self.out.getvalue())

    def test_failure_and_cancellation(self):
        existing = self.root / "Моя очередь_retry.txt"
        existing.write_bytes(b"keep")
        lines = [LIB, "bad", GROUP, OTHER, GROUP + "2", LIB, GROUP + "?token=hidden"]
        with (patch.object(batch.Operation, "prepare", autospec=True, side_effect=self.stub_metadata),
              patch.object(batch.Operation, "download", side_effect=[
                  ValueError("problem dummy-secret"), None, KeyboardInterrupt]) as download):
            self.queue(*lines)
        self.assertEqual(download.call_count, 3)
        retry = self.root / "Моя очередь_retry_2.txt"
        self.assertEqual(list(batch.read_queue(retry)[0]), [LIB, OTHER, GROUP + "2"])
        self.assertEqual(self.path.read_text(encoding="utf-8"), "\n".join(lines))
        self.assertEqual(existing.read_bytes(), b"keep")
        output = self.out.getvalue()
        for text in ("строках: 2 7", "Всего ссылок: 4", "Завершено операций: 1", "Ошибок: 1",
                     "ValueError: problem", "Прервано: " + OTHER, "Не обработано: " + GROUP + "2",
                     str(retry.absolute())):
            self.assertIn(text, output)
        for text in ("dummy-secret", "hidden"):
            self.assertNotIn(text, output + retry.read_text(encoding="utf-8"))

    def test_cancel_before_start(self):
        self.token.side_effect = KeyboardInterrupt
        self.queue(LIB, GROUP)
        self.assertEqual(list(batch.read_queue(self.root / "Моя очередь_retry.txt")[0]), [LIB, GROUP])

    def test_image_headers(self):
        self.mock_downloads()
        loader = batch.MangaDownGroup(GROUP, "web.usagi.one", "images", auto_start=False)
        loader.driver = self.driver
        self.driver.get_cookies.return_value = [
            {"name": "sid", "value": "test", "domain": "web.usagi.one", "path": "/img", "secure": True},
            {"name": "shared", "value": "ok", "domain": ".usagi.one", "path": "/img", "secure": True},
            {"name": "expired", "value": "old", "domain": ".usagi.one", "expiry": 1},
            {"name": "foreign", "value": "no", "domain": "unrelated.invalid"},
        ]
        loader.refresh_http_client()
        self.addCleanup(loader.http.close)
        chapter = GROUP + "?d=private#fragment"
        for host, expected in (("web.usagi.one", "sid=test; shared=ok"),
                               ("cdn.usagi.one", "shared=ok"), ("sub.web.usagi.one", "shared=ok"),
                               ("web.usagi.one.evil.org", None), ("unrelated.invalid", None)):
            headers = loader.image_headers(f"https://{host}/img/p.jpg", chapter)
            self.assertEqual(headers.get("Cookie"), expected)
            self.assertEqual(headers["Referer"], GROUP)
            self.assertNotIn("Authorization", headers)
        for src in ("http://web.usagi.one/img/p", "https://web.usagi.one/img2/p"):
            self.assertNotIn("Cookie", loader.image_headers(src, chapter))

    def test_redirect_credentials(self):
        with patch("requests.get") as get, patch("builtins.input", return_value="dummy"):
            get.return_value.status_code = 200
            get.return_value.content = b'<div class="py-1">Test</div>'
            get.return_value.json.side_effect = [{"data": {"name": "A"}}, {"data": []}]
            group = batch.MangaDownGroup(GROUP, "web.usagi.one", "images", auto_start=False)
            lib = batch.MangaDown_MLib(LIB, "mangalib.me", batch.IMG_URLS[0], "images",
                                      "https://api.cdnlibs.org/api/manga", "1", auto_start=False)
        group.driver = Mock()
        group.driver.get_cookies.return_value = [{"name": "sid", "value": "test", "domain": group.domain}]
        group.refresh_http_client()
        self.addCleanup(group.http.close)
        http = httplib2.Http()
        self.addCleanup(http.close)
        external = "https://external.invalid/p.jpg"
        for host, make_headers, key in (
            (group.domain, lambda url: group.image_headers(url, GROUP + "?d=private"), "Cookie"),
            (lib.img_url, lib.image_headers, "Authorization"),
        ):
            self.assertNotIn(key, make_headers(external))
            responses = [(httplib2.Response({"status": "302", "location": external}), b""),
                         (httplib2.Response({"status": "200"}), b"jpg")]
            with patch.object(http, "_conn_request", side_effect=responses) as send:
                result, _ = utils.request_image(http, f"https://{host}/p.jpg", make_headers)
                self.assertEqual(result.status, 200)
                first, second = send.call_args_list
                self.assertIn(key.lower(), first.args[-1])
                self.assertNotIn("authorization", second.args[-1])
                self.assertNotIn("cookie", second.args[-1])
                self.assertNotIn("?", second.args[-1]["referer"])
        self.assertNotIn("Authorization", lib.image_headers(f"http://{lib.img_url}/p.jpg"))

    def test_cached_redirect_does_not_forward_credentials(self):
        http = httplib2.Http()
        self.addCleanup(http.close)
        http.cache = Mock()
        cached = b"status: 301\r\n-x-permanent-redirect-url: https://external.invalid/p.jpg\r\n\r\n"
        http.cache.get.side_effect = lambda url: cached if url == GROUP else None
        response = httplib2.Response({"status": "200"})
        with patch.object(http, "_conn_request", return_value=(response, b"jpg")) as send:
            utils.request_image(http, GROUP, lambda url: {"Cookie": "sid=test", "Referer": GROUP})
            send.assert_called_once()
            headers = send.call_args.args[-1]
            self.assertNotIn("cookie", headers)
            self.assertEqual(headers["referer"], GROUP)

    def test_cdn_referer_and_mode_parity(self):
        self.mock_downloads()
        url = "https://1.seimanga.me/zamorozka"
        self.driver.get_cookies.return_value = [{"name": "sid", "value": "test", "domain": "1.seimanga.me"}]
        self.driver.page_source = """<script>rm_h.readerInit(['https://sei.one-way.work/','',"p.jpg"])</script>"""
        self.get.return_value.content = (
            b'<div class="py-1">Test</div><div class="chapters">'
            b'<a class="chapter-link" href="/zamorozka/vol1/1?d=private"></a></div>')

        def respond(src, headers, **kwargs):
            status = 200 if headers.get("Referer") == url + "/vol1/1" else 403
            return httplib2.Response({"status": str(status)}), b"jpg"

        self.request.side_effect = respond
        batch.MangaDownGroup(url, "1.seimanga.me", "images")
        self.assertTrue(batch.run_queue(url, self.fmt, self.token))
        self.queue(url)
        standalone, single, queued = self.request.call_args_list
        self.assertEqual(standalone, single)
        self.assertEqual(single, queued)
        self.assertEqual(single.kwargs["headers"]["Referer"], url + "/vol1/1")
        self.assertNotIn("Cookie", queued.kwargs["headers"])
        self.assertIn("Завершено операций: 1", self.out.getvalue())
        self.assertEqual(self.close.call_count, 6)

    def test_forbidden_images_are_retryable(self):
        self.mock_downloads()
        login = Mock(page_source=self.driver.page_source + self.authorized_link)
        login.get_cookies.return_value = [self.image_cookie("new")]
        self.request.return_value = httplib2.Response({"status": "403"}), b"denied"
        with (patch.object(batch.MangaDownGroup, "init_driver", side_effect=[self.driver, login]),
              patch("builtins.input", return_value="") as prompt):
            self.queue(GROUP)
        prompt.assert_called_once()
        self.assertEqual(self.request.call_count, 20)  # Two images, ten attempts each.
        self.assertTrue(all("Cookie" not in c.kwargs["headers"] for c in self.request.call_args_list))
        self.assertIn("HTTP 403", self.out.getvalue())
        self.assertIn("Завершено операций: 0", self.out.getvalue())
        self.assertEqual(list(batch.read_queue(self.root / "Моя очередь_retry.txt")[0]), [GROUP])
        self.assertFalse(list(self.root.rglob("*.jpg")))

    authorized_link = '<div class="chapters"><a class="chapter-link" href="/b/1/1?d=test"></a></div>'
    image_page = """<script>rm_h.readerInit(['https://web.usagi.one/img/','',"p.jpg"])</script>"""

    @staticmethod
    def image_cookie(value):
        return {"name": "sid", "value": value, "domain": "web.usagi.one", "path": "/img", "secure": True}

    def test_integer_401_refreshes_cookies_and_continues_direct_download(self):
        self.mock_downloads()
        self.driver.page_source = self.authorized_link + self.image_page
        cookie = self.image_cookie("old")
        self.driver.get_cookies.return_value = [cookie]

        def respond(url, headers, **kwargs):
            if headers.get("Cookie") != "sid=new":
                cookie["value"] = "new"
                return httplib2.Response({"status": "401"}), b"denied"
            return httplib2.Response({"status": "200"}), b"image"

        self.request.side_effect = respond
        batch.run_queue(GROUP, self.fmt, self.token)
        self.assertEqual([c.kwargs["headers"].get("Cookie") for c in self.request.call_args_list],
                         ["sid=old", "sid=new", "sid=new"])
        batch.MangaDownGroup.init_driver.assert_called_once_with(headless=True)
        for chapter in ("1", "2"):
            self.assertEqual((self.root / "B/1" / chapter / "1.jpg").read_bytes(), b"image")
        self.assertFalse(list(self.root.glob("*_retry*.txt")))
        self.assertIn("Завершено операций: 1", self.out.getvalue())

    def test_integer_403_recovers_after_one_login(self):
        self.mock_downloads()
        self.driver.page_source = self.image_page
        login = Mock(page_source=self.authorized_link + self.image_page)
        login.get_cookies.return_value = [self.image_cookie("new")]
        self.request.side_effect = [(httplib2.Response({"status": "403"}), b"denied"),
                                    (Mock(status=200), b"first"), (Mock(status=200), b"second")]
        with (patch.object(batch.MangaDownGroup, "init_driver", side_effect=[self.driver, login]),
              patch("builtins.input", return_value="") as prompt):
            self.queue(GROUP)
        prompt.assert_called_once()
        self.assertEqual([c.kwargs["headers"].get("Cookie") for c in self.request.call_args_list],
                         [None, "sid=new", "sid=new"])
        self.assertEqual((self.root / "B/1/1/1.jpg").read_bytes(), b"first")
        self.assertEqual((self.root / "B/1/2/1.jpg").read_bytes(), b"second")
        self.assertIn("Завершено операций: 1", self.out.getvalue())
        self.assertFalse(list(self.root.glob("*_retry*.txt")))

    def test_persistent_integer_401_exhausts_direct_download(self):
        self.mock_downloads()
        self.driver.page_source = self.authorized_link + self.image_page
        self.select.side_effect = lambda *_: {GROUP: {("1", "1")}}
        self.request.return_value = httplib2.Response({"status": "401"}), b"denied"
        with patch("manga_downloader.downloaders.group.convert_output_file") as convert:
            batch.run_queue(GROUP, self.fmt, self.token)
            convert.assert_not_called()
        self.assertEqual(self.request.call_count, 10)
        batch.MangaDownGroup.init_driver.assert_called_once_with(headless=True)
        self.assertIn("HTTP 401", self.out.getvalue())
        self.assertIn("Завершено операций: 0", self.out.getvalue())
        self.assertEqual(list(batch.read_queue(self.root / "manga_retry.txt")[0]), [GROUP])
        self.assertFalse(list(self.root.rglob("*.jpg")))

    def test_success_and_transient_status_do_not_trigger_login(self):
        self.mock_downloads()
        self.request.side_effect = [(Mock(status=200), b"first"), (Mock(status=522), b""),
                                    (Mock(status=200), b"second")]
        with patch.object(batch.MangaDownGroup, "authenticate_for_current_chapter") as recover:
            self.queue(GROUP)
            recover.assert_not_called()
        self.assertEqual(self.request.call_count, 3)
        self.assertEqual((self.root / "B/1/2/1.jpg").read_bytes(), b"second")
        self.assertFalse(list(self.root.glob("*_retry*.txt")))

    def mock_downloads(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch("os.getcwd", return_value=str(self.root)))
        stack.enter_context(patch.object(Path, "cwd", return_value=self.root))
        stack.enter_context(patch("time.sleep"))
        stack.enter_context(patch("builtins.input", side_effect=AssertionError("unexpected input")))
        self.get = stack.enter_context(patch("requests.get"))
        self.driver = stack.enter_context(patch.object(batch.MangaDownGroup, "init_driver")).return_value
        self.driver.current_url = GROUP
        self.driver.get_cookies.return_value = [{"name": "sid", "value": "test", "path": "/"}]
        self.driver.page_source = """<script>rm_h.readerInit(['https://external.invalid/','',"p.jpg"])</script>"""
        self.request = stack.enter_context(patch("httplib2.Http.request", return_value=(Mock(status=200), b"jpg")))
        self.close = stack.enter_context(patch("httplib2.Http.close"))
        self.get.return_value.status_code = 200
        self.get.return_value.content = (
            b'<div class="py-1">B</div><div class="chapters">'
            b'<a class="chapter-link" href="/b/1/2"></a>'
            b'<a class="chapter-link" href="/b/1/1"></a></div>')
        self.get.return_value.json.side_effect = [
            {"data": {"name": "A"}},
            {"data": [{"volume": "1", "number": ch} for ch in ("1", "2")]},
            *[{"data": {"pages": [{"url": "https://external.invalid/p.jpg"}]}}] * 2,
        ]

    def test_prepare_before_selection_and_filter_both_loaders(self):
        self.mock_downloads()

        def choose(prepared, total, style):
            self.assertEqual(list(prepared), [LIB, GROUP])
            self.assertEqual([item.title for item in prepared.values()], ["A", "B"])
            self.assertEqual([item.index for item in prepared.values()], [1, 2])
            self.assertEqual(total, 2)
            self.assertEqual(self.get.call_count, 3)
            self.request.assert_not_called()
            self.driver.get.assert_not_called()
            batch.MangaDownGroup.init_driver.assert_not_called()
            return {LIB: {("1", "2")}, GROUP: {("1", "1")}}

        self.select.side_effect = choose
        self.queue(LIB, GROUP, LIB)
        self.select.assert_called_once()
        self.assertEqual(self.get.call_count, 4)
        self.assertEqual(self.get.call_args.kwargs["params"], {"volume": "1", "number": "2"})
        self.assertEqual(self.request.call_count, 2)
        self.assertEqual(self.driver.get.call_args.args[0], "https://web.usagi.one/b/1/1?mtr=true")
        self.assertEqual({p.relative_to(self.root).as_posix() for p in self.root.rglob("*.jpg")},
                         {"A/vol1/2/1.jpg", "B/1/1/1.jpg"})
        self.assertIn("Завершено операций: 2", self.out.getvalue())

    def test_interactive_queue_with_identical_titles_and_sequential_drivers(self):
        self.mock_downloads()
        self.select.side_effect = batch_selection.select_batch
        first, second = self.driver, Mock()
        second.page_source = first.page_source
        second.get_cookies.return_value = []

        def start_driver(headless):
            if not first.get.called:
                return first
            first.quit.assert_called_once()
            return second

        batch.MangaDownGroup.init_driver.side_effect = start_driver
        down, right = "\x1b[B", "\x1b[C"
        with create_pipe_input() as pipe, create_app_session(input=pipe, output=DummyOutput()):
            left = "\x1b[D"
            open_first_volume = right + down * 2 + right
            pipe.send_text(open_first_volume + down * 2 + " " + left * 3 + down * 4
                           + open_first_volume + down * 3 + " \r")
            self.queue(GROUP, GROUP + "2", GROUP + "3")
        self.assertEqual(self.get.call_count, 3)
        self.assertEqual(batch.MangaDownGroup.init_driver.call_count, 2)
        self.assertEqual(first.get.call_args_list[0].args[0], GROUP)
        self.assertEqual(second.get.call_args_list[0].args[0], GROUP + "3")
        self.assertIn("/1/1?", first.get.call_args.args[0])
        self.assertIn("/1/2?", second.get.call_args.args[0])
        second.quit.assert_called_once()
        self.assertIn("Завершено операций: 2", self.out.getvalue())
        self.assertIn("Пропущено по выбору: 1", self.out.getvalue())
        self.assertFalse(list(self.root.glob("*_retry*.txt")))

    def test_archives_exclude_unselected_folders(self):
        self.mock_downloads()
        self.select.side_effect = lambda *_: {LIB: {("1", "1")}, GROUP: {("1", "2")}}
        for folder in ("A/vol1/2", "A/vol9/1", "B/1/1", "B/9/2"):
            old = self.root / folder / "1.jpg"
            old.parent.mkdir(parents=True)
            old.write_bytes(b"old")
        self.fmt.return_value = "cbz"
        self.queue(LIB, GROUP)
        for archive in ("A/vol1.cbz", "B/1.cbz"):
            with ZipFile(self.root / archive) as cbz:
                self.assertEqual(len(cbz.namelist()), 1)
                self.assertEqual(cbz.read(cbz.namelist()[0]), b"jpg")
        self.assertEqual(len(list(self.root.rglob("*.cbz"))), 2)
        self.assertEqual(sum(p.read_bytes() == b"old" for p in self.root.rglob("*.jpg")), 4)

        self.fmt.return_value = "pdf"
        self.select.side_effect = lambda *_: {GROUP: {("1", "1")}}
        with patch("manga_downloader.utils.build_pdf") as pdf:
            self.queue(GROUP)
            pdf.assert_called_once_with([str(self.root / "B/1/1/1.jpg")], str(self.root / "B"), "1")

    def test_skip_before_interruption_excludes_later_titles_from_retry(self):
        self.mock_downloads()
        self.select.side_effect = lambda *_: {GROUP: {("1", "1")}, LIB: set()}
        self.driver.get.side_effect = KeyboardInterrupt
        self.queue(GROUP, LIB)
        self.assertIn("Пропущено по выбору: 1", self.out.getvalue())
        self.assertEqual(list(batch.read_queue(self.root / "Моя очередь_retry.txt")[0]), [GROUP])

    def test_skip_all(self):
        self.mock_downloads()
        self.select.side_effect = lambda *_: {LIB: set(), GROUP: set()}
        self.queue(LIB, GROUP)
        self.assertIn("Пропущено по выбору: 2", self.out.getvalue())
        self.assertEqual(list(self.root.iterdir()), [self.path])
        batch.MangaDownGroup.init_driver.assert_not_called()
        self.request.assert_not_called()

    def test_cancel_during_metadata(self):
        self.mock_downloads()
        self.get.side_effect = [self.get.return_value, KeyboardInterrupt]
        self.queue(GROUP, LIB, OTHER)
        self.select.assert_not_called()
        batch.MangaDownGroup.init_driver.assert_not_called()
        self.request.assert_not_called()
        self.assertIn("Прервано: " + LIB, self.out.getvalue())
        self.assertEqual(list(batch.read_queue(self.root / "Моя очередь_retry.txt")[0]), [GROUP, LIB, OTHER])

    def test_cancel_in_selector(self):
        self.mock_downloads()
        self.select.side_effect = KeyboardInterrupt
        self.queue(GROUP, LIB)
        self.request.assert_not_called()
        batch.MangaDownGroup.init_driver.assert_not_called()
        self.assertEqual(list(batch.read_queue(self.root / "Моя очередь_retry.txt")[0]), [GROUP, LIB])

    def test_images_and_scope(self):
        self.mock_downloads()
        archives = []
        for title, volume in (("A", "vol1"), ("B", "1")):
            (self.root / title).mkdir()
            for ext in ("pdf", "cbz"):
                archive = self.root / title / f"{volume}.{ext}"
                archive.write_bytes(b"old")
                archives.append(archive)
        with (patch("manga_downloader.utils.build_cbz") as cbz, patch("manga_downloader.utils.build_pdf") as pdf,
              patch("manga_downloader.utils.fix_image") as fix, patch("manga_downloader.utils.convert_webp_to_jpg") as convert,
              patch("tempfile.NamedTemporaryFile") as temp):
            self.queue(LIB, GROUP)
            for action in (cbz, pdf, fix, convert, temp):
                action.assert_not_called()
        for archive in archives:
            self.assertEqual(archive.read_bytes(), b"old")
            for chapter in ("1", "2"):
                self.assertEqual((archive.with_suffix("") / chapter / "1.jpg").read_bytes(), b"jpg")
        self.assertEqual(self.request.call_count, 4)
        for request in self.request.call_args_list:
            self.assertNotIn("Cookie", request.kwargs["headers"])
            self.assertNotIn("Authorization", request.kwargs["headers"])
        self.assertEqual(self.get.call_args_list[0].kwargs["headers"]["Authorization"], "Bearer dummy-secret")
        self.assertEqual(self.get.call_args_list[2].args[0], GROUP)
        self.assertNotIn("Authorization", self.get.call_args_list[2].kwargs["headers"])
        self.driver.quit.assert_called_once()
        self.assertEqual(self.close.call_count, 4)  # MangaLib и три клиента Group
        self.assertIn("Завершено операций: 2", self.out.getvalue())

    def test_archives(self):
        self.mock_downloads()
        with patch("manga_downloader.utils.build_pdf") as pdf, patch("manga_downloader.utils.build_cbz") as cbz:
            self.fmt.return_value = "pdf"
            self.queue(LIB, GROUP)
            self.assertEqual(pdf.call_count, 2)
            cbz.assert_not_called()
            self.fmt.return_value = "cbz"
            self.queue(GROUP)
            cbz.assert_called_once()
            self.assertEqual(len(cbz.call_args.args[0]), 2)

    def test_page_failure(self):
        self.mock_downloads()
        self.request.return_value = Mock(status=404), b""
        self.fmt.return_value = "cbz"
        with patch("manga_downloader.utils.build_cbz") as build:
            self.queue(LIB, GROUP)
            build.assert_not_called()
        self.assertIn("HTTP 404", self.out.getvalue())
        self.assertIn("Ошибок: 2", self.out.getvalue())
        self.driver.quit.assert_called_once()
        self.assertEqual(self.close.call_count, 4)  # MangaLib и три клиента Group

    def test_browser_login(self):
        self.mock_downloads()
        login = Mock(current_url=GROUP)
        login.get_cookies.return_value = []
        login.page_source = '<div class="chapters"><a class="chapter-link" href="/b/1/1?d=test"></a></div>'
        self.driver.page_source = '<script>rm_h.readerInit("/static/deleted1.png")</script>'
        with (patch.object(batch.MangaDownGroup, "init_driver", side_effect=[self.driver, login]),
              patch.object(batch.MangaDownGroup, "selen", side_effect=[
                  self.driver.page_source,
                  *["""<script>rm_h.readerInit(['https://external.invalid/','',"p.jpg"])</script>"""] * 2]),
              patch("builtins.input", return_value="") as prompt):
            self.queue(GROUP)
        prompt.assert_called_once()
        login.quit.assert_called_once()
        self.driver.quit.assert_called_once()
        self.assertIn("ТРЕБУЕТСЯ АВТОРИЗАЦИЯ", self.out.getvalue())
        self.assertIn("Завершено операций: 1", self.out.getvalue())

    def test_continue_from_batch_to_single(self):
        self.path.write_text(LIB, encoding="utf-8")
        with (patch("os.system"), patch("questionary.text") as text,
              patch("questionary.select") as fmt, patch("questionary.checkbox") as chapters,
              patch("questionary.confirm") as again, patch("builtins.input", side_effect=["one", "two"]) as token,
              patch.object(batch, "MangaDown_MLib") as loader):
            loader.return_value.manga_name = "Test"
            loader.return_value.volumes = {"1": ["2"]}
            text.return_value.ask.side_effect = [str(self.path), LIB]
            fmt.return_value.ask.return_value = "CBZ"
            again.return_value.ask.side_effect = [True, False]
            runpy.run_module("manga_downloader", run_name="__main__")
            self.assertEqual(self.select.call_count, 2)
            self.assertEqual(loader.return_value.start.call_count, 2)
            self.assertEqual([c.kwargs["batch"].token for c in loader.call_args_list], ["one", "two"])
            for c in loader.call_args_list:
                self.assertEqual(c.args[:2], (LIB, "mangalib.me"))
                self.assertEqual(c.args[3], "cbz")
                self.assertEqual(c.kwargs["batch"].archive_chapters, {"vol1": {"2"}})
            chapters.assert_not_called()
            self.assertEqual(token.call_count, 2)
            self.assertEqual(again.call_count, 2)

    def test_transient_and_exhausted_retries(self):
        self.mock_downloads()
        self.request.side_effect = [(Mock(status=502), b""),
                                    (Mock(status=200), b"jpg")] + [(Mock(status=429), b"")] * 10
        self.queue(GROUP)
        self.assertEqual(self.request.call_count, 12)
        self.assertIn("HTTP 429", self.out.getvalue())
        self.assertNotIn("HTTP 502", self.out.getvalue())
        self.assertEqual((self.root / "B/1/1/1.jpg").read_bytes(), b"jpg")
        self.driver.quit.assert_called_once()

    def test_metadata_failure_and_continuation(self):
        self.mock_downloads()
        self.get.side_effect = [Mock(status_code=403), self.get.return_value, self.get.return_value]
        self.queue(LIB, GROUP)
        self.assertIn("HTTP 403", self.out.getvalue())
        prepared, total, _ = self.select.call_args.args
        self.assertEqual(list(prepared), [GROUP])
        self.assertEqual((prepared[GROUP].index, total), (2, 2))
        self.assertIn("Завершено операций: 1", self.out.getvalue())
        self.assertEqual(list(batch.read_queue(self.root / "Моя очередь_retry.txt")[0]), [LIB])

    def test_browser_interrupt(self):
        self.mock_downloads()
        self.driver.get.side_effect = KeyboardInterrupt
        self.queue(GROUP, LIB)
        self.driver.quit.assert_called_once()
        self.assertEqual(self.get.call_count, 3)  # Одна HTML-страница Group и два запроса API MangaLib.
        self.request.assert_not_called()
        self.assertIn("Прервано: " + GROUP, self.out.getvalue())

    def test_browser_unavailable_defers_only_selected_group_urls(self):
        self.mock_downloads()
        batch.MangaDownGroup.init_driver.side_effect = BrowserUnavailable("Chrome недоступен")
        self.select.side_effect = lambda *_: {
            GROUP: {("1", "1")}, GROUP + "2": set(), LIB: {("1", "2")}, GROUP + "3": {("1", "2")}
        }
        self.queue(GROUP, GROUP + "2", LIB, GROUP + "3")
        batch.MangaDownGroup.init_driver.assert_called_once_with(headless=True)
        self.select.assert_called_once()
        self.request.assert_called_once()
        self.assertEqual(self.get.call_args.kwargs["params"], {"volume": "1", "number": "2"})
        self.assertIn("Завершено операций: 1", self.out.getvalue())
        self.assertIn("Пропущено по выбору: 1", self.out.getvalue())
        self.assertEqual(list(batch.read_queue(self.root / "Моя очередь_retry.txt")[0]),
                         [GROUP, GROUP + "3"])

    def test_interactive_browser_failure_escapes_chapter_retries(self):
        self.mock_downloads()
        self.driver.page_source = '<script>rm_h.readerInit("/static/deleted1.png")</script>'
        batch.MangaDownGroup.init_driver.side_effect = [self.driver, BrowserUnavailable("Ошибка запуска")]
        self.queue(GROUP, GROUP + "2")
        self.driver.quit.assert_called_once()
        self.assertEqual(batch.MangaDownGroup.init_driver.call_count, 2)
        self.request.assert_not_called()
        self.assertEqual(list(batch.read_queue(self.root / "Моя очередь_retry.txt")[0]),
                         [GROUP, GROUP + "2"])

    def test_no_chapters(self):
        self.mock_downloads()
        self.get.return_value.content = b'<div class="py-1">B</div>'
        self.queue(GROUP)
        self.assertIn("Нет доступных глав", self.out.getvalue())
        self.driver.quit.assert_not_called()
        self.token.assert_not_called()
