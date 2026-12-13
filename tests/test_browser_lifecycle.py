import tempfile
import unittest
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from dataclasses import replace
from io import StringIO
from pathlib import Path
from unittest.mock import Mock, call, patch

from selenium.common.exceptions import SessionNotCreatedException, WebDriverException
from selenium.webdriver.chrome.options import Options

from manga_downloader.browser import lifecycle as life
from manga_downloader.browser import recovery as recovery
from manga_downloader.browser import windows_jobs as win
from manga_downloader.exceptions import BrowserUnavailable
from manga_downloader.downloaders.group import MangaDownGroup


class IsolatedTest(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.enter = stack.enter_context
        self.output = self.enter(redirect_stdout(StringIO()))
        self.errors = self.enter(redirect_stderr(StringIO()))
        self.root = Path(self.enter(tempfile.TemporaryDirectory()))
        self.profile = self.root / "Моя папка" / "chrome_profile"
        self.profile.mkdir(parents=True)
        self.path = win.canonical(self.profile)
        self.api = self.enter(patch.object(win, "kernel", Mock()))
        self.api.CreateMutexW.return_value = 10
        self.api.WaitForSingleObject.return_value = 0


class JobTests(IsolatedTest):
    def setUp(self):
        super().setUp()
        self.api.CreateJobObjectW.return_value = 11

        def init(storage, count, flags, size):
            size._obj.value = 128
            return storage is not None

        def create(path, cmd, pa, ta, inherit, flags, env, cwd, startup, info):
            self.assertFalse(inherit)
            self.assertTrue(flags & win.EXTENDED_STARTUPINFO_PRESENT)
            self.assertIsNotNone(startup._obj.attributes)
            self.assertIn("--port=12345", cmd.value)
            info._obj.process = 12
            info._obj.thread = 13
            return True

        self.api.InitializeProcThreadAttributeList.side_effect = init
        self.api.CreateProcessW.side_effect = create
        self.service = life.JobService(port=12345)
        self.addCleanup(self.service.stop)

    def test_assignment_is_part_of_creation(self):
        self.service._start_process("driver.exe")
        self.api.CreateJobObjectW.assert_called_once_with(None, None)
        config = self.api.SetInformationJobObject.call_args.args
        self.assertEqual(config[:2], (11, 9))
        self.assertEqual(config[2]._obj.Basic.LimitFlags, win.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE)
        attributes = self.api.UpdateProcThreadAttribute.call_args.args
        self.assertEqual(attributes[2], win.PROC_THREAD_ATTRIBUTE_JOB_LIST)
        self.assertEqual(attributes[3]._obj.value, 11)
        names = [entry[0] for entry in self.api.method_calls]
        self.assertLess(names.index("SetInformationJobObject"), names.index("UpdateProcThreadAttribute"))
        self.assertLess(names.index("UpdateProcThreadAttribute"), names.index("CreateProcessW"))
        self.assertEqual(self.api.CreateProcessW.call_args.args[8]._obj.attributes,
                         win.ct.addressof(attributes[0]))
        self.api.DeleteProcThreadAttributeList.assert_called_once()
        self.api.CloseHandle.assert_called_once_with(13)
        self.api.WaitForSingleObject.return_value = win.WAIT_TIMEOUT
        self.service.assert_process_still_running()
        self.service.stop()
        self.service.stop()
        self.api.TerminateJobObject.assert_called_once_with(11, 1)
        self.assertEqual(self.api.CloseHandle.call_args_list, [call(13), call(11), call(12)])

    def test_create_and_configuration_fail_closed(self):
        self.api.CreateJobObjectW.return_value = None
        with self.assertRaisesRegex(BrowserUnavailable, "CreateJobObject"):
            self.service._start_process("driver.exe")
        self.api.CloseHandle.assert_not_called()
        self.api.CreateJobObjectW.return_value = 11
        self.api.SetInformationJobObject.return_value = False
        with self.assertRaisesRegex(BrowserUnavailable, "SetInformation"):
            self.service._start_process("driver.exe")
        self.api.CloseHandle.assert_called_once_with(11)
        self.api.CreateProcessW.assert_not_called()

    def test_assignment_failure_and_no_unmanaged_fallback(self):
        self.api.UpdateProcThreadAttribute.return_value = False
        with self.assertRaisesRegex(BrowserUnavailable, "JOB_LIST"):
            self.service._start_process("driver.exe")
        self.api.CreateProcessW.assert_not_called()
        self.api.DeleteProcThreadAttributeList.assert_called_once()
        self.api.CloseHandle.assert_called_once_with(11)
        self.api.UpdateProcThreadAttribute.return_value = True
        self.api.CreateProcessW.side_effect = None
        self.api.CreateProcessW.return_value = False
        with self.assertRaisesRegex(BrowserUnavailable, "CreateProcessW"):
            self.service._start_process("driver.exe")
        self.api.CreateProcessW.assert_called_once()
        self.assertEqual(self.api.CloseHandle.call_count, 2)
        self.assertEqual(self.api.DeleteProcThreadAttributeList.call_count, 2)

    def test_job_cleanup_failure_closes_both_handles(self):
        self.service._start_process("driver.exe")
        self.api.TerminateJobObject.return_value = False
        with self.assertRaises(BrowserUnavailable):
            self.service.stop()
        self.api.CloseHandle.assert_has_calls([call(11), call(12)])

    def test_retry_launches_with_a_fresh_job(self):
        self.api.CreateJobObjectW.side_effect = [11, 21]
        browser = life.BrowserLifecycle(self.profile)
        driver = Mock()

        def launch(options, service):
            service.port = 12345
            service.path = "driver.exe"
            service._start_process(service.path)
            if service.job == 11:
                raise SessionNotCreatedException("Chrome failed to start: crashed")
            return driver

        with patch.object(life.webdriver, "Chrome", side_effect=launch), patch.object(life, "recover", return_value=2):
            active = browser.start(Options())
            self.assertEqual(browser.service.job, 21)
            self.api.TerminateJobObject.assert_called_once_with(11, 1)
            browser.close(active)
        self.assertEqual(self.api.CreateProcessW.call_count, 2)
        self.assertEqual(self.api.TerminateJobObject.call_args_list, [call(11, 1), call(21, 1)])

    def test_profile_lock_conflict_and_abandonment(self):
        self.api.WaitForSingleObject.return_value = win.WAIT_TIMEOUT
        with self.assertRaisesRegex(BrowserUnavailable, "занят"):
            with win.profile_lock(self.path):
                self.fail("conflicting owner")
        self.api.ReleaseMutex.assert_not_called()
        self.api.CloseHandle.assert_called_once_with(10)
        self.api.WaitForSingleObject.return_value = win.WAIT_ABANDONED
        with self.assertRaises(KeyboardInterrupt):
            with win.profile_lock(win.canonical(self.profile / ".." / "chrome_profile")):
                raise KeyboardInterrupt
        first, second = self.api.CreateMutexW.call_args_list
        self.assertEqual(first, second)
        self.api.ReleaseMutex.assert_called_once_with(10)
        self.assertEqual(self.api.CloseHandle.call_count, 2)


class BrowserTests(IsolatedTest):
    def setUp(self):
        super().setUp()
        self.scan = self.enter(patch.object(life, "recover", return_value=2))
        self.start = self.enter(patch.object(life.webdriver, "Chrome"))
        self.options = Options()
        self.options.binary_location = "chrome.exe"
        self.browser = life.BrowserLifecycle(self.profile)
        self.driver = Mock()
        self.crash = SessionNotCreatedException("Chrome instance exited. token=private", stacktrace=["secret"])

    def test_normal_and_interactive_transition(self):
        self.start.return_value = self.driver
        first = self.browser.start(self.options)
        self.browser.stop_driver(first)
        self.api.ReleaseMutex.assert_not_called()
        second = self.browser.start(Options())
        self.browser.close(second)
        self.api.CreateMutexW.assert_called_once()
        self.api.ReleaseMutex.assert_called_once()
        self.assertEqual(self.driver.quit.call_count, 2)
        self.scan.assert_not_called()
        self.assertEqual(self.output.getvalue(), "")

    def test_busy_profile_never_launches_or_scans(self):
        self.api.WaitForSingleObject.return_value = win.WAIT_TIMEOUT
        with self.assertRaises(BrowserUnavailable):
            self.browser.start(self.options)
        self.browser.close(None)
        self.start.assert_not_called()
        self.scan.assert_not_called()

    def test_cleanup_precedes_diagnostics_and_retry(self):
        def start(options, service):
            self.api.CreateMutexW.assert_called_once()
            service.path = "driver.exe"
            if self.start.call_count == 1:
                service.job = 31
                service.process_handle = 32
                raise self.crash
            return self.driver

        def cleanup(profile, browser, driver):
            self.assertEqual((profile, browser, driver), (self.path, "chrome.exe", "driver.exe"))
            self.api.CloseHandle.assert_has_calls([call(31), call(32)])
            self.api.ReleaseMutex.assert_not_called()
            return 2

        self.start.side_effect = start
        self.scan.side_effect = cleanup
        driver = self.browser.start(self.options)
        self.browser.close(driver)
        self.assertEqual(self.start.call_count, 2)
        self.assertIsNot(self.start.call_args_list[0].kwargs["service"], self.start.call_args.kwargs["service"])
        self.scan.assert_called_once()
        self.driver.quit.assert_called_once()
        self.api.ReleaseMutex.assert_called_once()
        self.assertIn("восстановлена", self.output.getvalue())
        self.assertNotIn("private", self.output.getvalue() + self.errors.getvalue())

    def test_no_retry_after_failed_cleanup_or_empty_search(self):
        self.start.side_effect = self.crash
        self.scan.side_effect = [0, TimeoutError("private")]
        for _ in range(2):
            self.start.reset_mock()
            with self.assertRaises(BrowserUnavailable) as failure:
                self.browser.start(self.options)
            self.browser.close(None)
            self.assertNotIn("private", str(failure.exception))
            self.start.assert_called_once()
        self.assertEqual(self.scan.call_count, 2)

    def test_retry_failure_is_final(self):
        self.start.side_effect = self.crash
        with self.assertRaisesRegex(BrowserUnavailable, "Повторный"):
            self.browser.start(self.options)
        self.browser.close(None)
        self.assertEqual(self.start.call_count, 2)
        self.scan.assert_called_once()

    def test_startup_error_classification(self):
        for message in ("Chrome failed to start: crashed", "DevToolsActivePort file doesn't exist",
                        "user data directory is already in use", "Chrome profile already in use"):
            self.assertTrue(life.startup_failure(WebDriverException(message)))
        for error in (SessionNotCreatedException("This version of ChromeDriver only supports Chrome version 120"),
                      SessionNotCreatedException("invalid capabilities"), WebDriverException("network"),
                      ValueError("Chrome failed to start: crashed")):
            self.start.side_effect = error
            with self.assertRaises(BrowserUnavailable):
                self.browser.start(self.options)
            self.browser.close(None)
        self.scan.assert_not_called()

    def test_interrupted_initialization_and_quit_failure(self):
        self.start.return_value = self.driver
        self.driver.command_executor.set_timeout.side_effect = KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            self.browser.start(self.options)
        self.driver.quit.assert_called_once()
        self.browser.close(None)
        self.driver.quit.side_effect = RuntimeError("private")
        self.driver.command_executor.set_timeout.side_effect = None
        driver = self.browser.start(self.options)
        with self.assertRaises(BrowserUnavailable):
            self.browser.close(driver)
        self.assertEqual(self.api.ReleaseMutex.call_count, 2)
        self.scan.assert_not_called()

    def test_quit_error_never_turns_cancellation_into_a_recoverable_failure(self):
        self.start.return_value = self.driver
        self.driver.quit.side_effect = RuntimeError("private")
        driver = self.browser.start(self.options)
        with self.assertRaises(KeyboardInterrupt):
            try:
                raise KeyboardInterrupt
            finally:
                self.browser.close(driver)
        self.api.ReleaseMutex.assert_called_once()
        self.scan.assert_not_called()

    def test_failed_partial_job_cleanup_blocks_recovery(self):
        def launch(options, service):
            service.job, service.process_handle = 11, 12
            raise self.crash

        self.start.side_effect = launch
        self.api.TerminateJobObject.return_value = False
        with self.assertRaisesRegex(BrowserUnavailable, "TerminateJobObject"):
            self.browser.start(self.options)
        self.browser.close(None)
        self.api.ReleaseMutex.assert_called_once()
        self.scan.assert_not_called()

    def test_single_download_continues_after_recovery(self):
        self.start.side_effect = [self.crash, self.driver]
        with (patch("os.getcwd", return_value=str(self.root)),
              patch.object(MangaDownGroup, "get_manga_data"),
              patch.object(MangaDownGroup, "get_chapter_links"),
              patch.object(MangaDownGroup, "ensure_authenticated"),
              patch.object(MangaDownGroup, "create_path"),
              patch.object(MangaDownGroup, "refresh_http_client"),
              patch.object(MangaDownGroup, "download") as download,
              patch("manga_downloader.downloaders.group.convert_output_file")):
            loader = MangaDownGroup("https://web.usagi.one/a", "web.usagi.one", "images", auto_start=False)
            loader.links = ["/a/1/2"]
            loader.start()
            download.assert_called_once()
            self.assertEqual(loader.links, ["/a/1/2"])
            self.driver.quit.assert_called_once()
            self.api.ReleaseMutex.assert_called_once()


class RecoveryTests(IsolatedTest):
    def setUp(self):
        super().setUp()
        self.browser = str(self.root / "chrome.exe")
        self.driver = str(self.root / "chromedriver.exe")
        self.gone = self.enter(patch.object(recovery, "_parent_gone", return_value=True))
        self.parent = recovery.Process(21, 20, 100, self.driver, ("--enable-chrome-logs", "--port=1234"))
        self.chrome = recovery.Process(22, 21, 200, self.browser, (
            "--profile-directory=Default", "--disable-gpu", "--no-sandbox", "--disable-dev-shm-usage",
            "--enable-automation", "--remote-debugging-port=0", f"--user-data-dir={self.profile}"))
        self.child = recovery.Process(23, 22, 300, self.browser, ("--type=renderer",))
        self.tree = [self.parent, self.chrome, self.child]

    def confirm(self, *rows):
        return recovery.confirmed_tree(rows, self.path, self.browser, self.driver)

    def test_exact_profile_and_only_verified_descendants(self):
        other = self.profile.with_name("chrome_profile_backup")
        other.mkdir()
        unrelated = replace(self.chrome, pid=40, parent=39,
                            args=self.chrome.args[:-1] + (f"--user-data-dir={other}",))
        self.assertEqual(self.confirm(unrelated, *self.tree), self.tree)
        self.assertFalse(self.confirm(self.parent, replace(unrelated, parent=21)))
        self.assertFalse(self.confirm(self.parent, replace(self.chrome, args=self.chrome.args[1:])))
        self.assertFalse(self.confirm(*self.tree, replace(self.child, pid=30, image="other.exe")))
        self.assertFalse(self.confirm(self.parent, self.chrome, replace(self.child, created=100)))
        self.assertFalse(self.confirm(*self.tree, replace(self.chrome, pid=33, parent=40)))
        self.assertFalse(self.confirm(self.chrome, self.child))
        self.api.TerminateProcess.assert_not_called()

    def test_active_owner_and_ambiguous_driver(self):
        self.gone.return_value = False
        self.assertFalse(self.confirm(*self.tree))
        self.gone.return_value = True
        self.assertFalse(self.confirm(replace(self.parent, image="another.exe"), self.chrome))
        self.assertFalse(self.confirm(replace(self.parent, created=250), self.chrome))
        self.assertFalse(self.confirm(replace(self.parent, args=()), self.chrome))
        self.assertFalse(self.confirm(self.parent, replace(self.chrome, args=self.chrome.args * 2)))
        self.api.TerminateProcess.assert_not_called()

    def test_pid_reuse_before_termination(self):
        self.api.OpenProcess.return_value = 55
        self.api.WaitForSingleObject.return_value = win.WAIT_TIMEOUT

        def times(handle, creation, *unused):
            creation._obj.value = 100 if self.api.GetProcessTimes.call_count == 1 else 500
            return True

        def image(handle, flags, name, size):
            name.value = self.driver
            return True

        self.api.GetProcessTimes.side_effect = times
        self.api.QueryFullProcessImageNameW.side_effect = image
        with patch.object(win, "canonical", side_effect=lambda path: path):
            with self.assertRaisesRegex(BrowserUnavailable, "идентификатор"):
                recovery._terminate([self.parent])
        self.assertEqual(self.api.GetProcessTimes.call_count, 2)
        self.api.TerminateProcess.assert_not_called()
        self.api.CloseHandle.assert_called_once_with(55)

    def test_unverifiable_process_prevents_entire_cleanup(self):
        self.api.OpenProcess.side_effect = [51, None]
        with patch.object(recovery, "_verify"), self.assertRaises(BrowserUnavailable):
            recovery._terminate(self.tree)
        self.api.TerminateProcess.assert_not_called()
        self.api.CloseHandle.assert_called_once_with(51)

    def test_only_pinned_handles_used_for_termination_and_wait(self):
        self.api.OpenProcess.side_effect = [51, 52, 53]
        self.api.WaitForSingleObject.side_effect = [win.WAIT_TIMEOUT] * 3 + [0] * 3
        with patch.object(recovery, "_verify") as verify:
            self.assertEqual(recovery._terminate(self.tree), 3)
        self.assertEqual(verify.call_args_list, [call(51, self.parent), call(52, self.chrome),
                                                call(53, self.child)] * 2)
        self.assertEqual(self.api.TerminateProcess.call_args_list, [call(51, 1), call(52, 1), call(53, 1)])
        self.assertEqual(self.api.CloseHandle.call_count, 3)
        for wait in self.api.WaitForSingleObject.call_args_list[3:]:
            self.assertLessEqual(wait.args[1], win.TIMEOUT * 1000)

    def test_owner_rechecked_before_cleanup(self):
        self.api.OpenProcess.side_effect = [51, 52, 53]
        self.gone.return_value = False
        with patch.object(recovery, "_verify"):
            self.assertEqual(recovery._terminate(self.tree), 0)
        self.api.TerminateProcess.assert_not_called()
        self.assertEqual(self.api.CloseHandle.call_count, 3)

    def test_timeout_and_termination_failure(self):
        self.api.OpenProcess.return_value = 51
        self.api.WaitForSingleObject.return_value = win.WAIT_TIMEOUT
        for success in (True, False):
            self.api.TerminateProcess.return_value = success
            with patch.object(recovery, "_verify"), self.assertRaises(BrowserUnavailable):
                recovery._terminate([self.parent])
        self.assertEqual(self.api.CloseHandle.call_count, 2)
