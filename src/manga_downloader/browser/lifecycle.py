"""Chrome lifetime shared by interactive and batch downloads."""
import os
import sys
from contextlib import ExitStack

from selenium import webdriver
from selenium.common.exceptions import SessionNotCreatedException, WebDriverException
from selenium.webdriver.chrome.service import Service

from manga_downloader.browser import windows_jobs as win
from manga_downloader.browser.recovery import recover
from manga_downloader.exceptions import BrowserUnavailable


class JobService(Service):
    """Keep Selenium's driver discovery and readiness checks, own the Windows launch."""

    job = None
    process_handle = None

    def _start_process(self, path):
        self.job = win.create_job()
        try:
            self.process_handle = win.launch(self.job, path, self.command_line_args())
        except BaseException:
            self.stop()
            raise

    def assert_process_still_running(self):
        if win.kernel.WaitForSingleObject(self.process_handle, 0) != win.WAIT_TIMEOUT:
            raise BrowserUnavailable("ChromeDriver завершился до запуска браузера.")

    def stop(self):
        # Selenium also calls stop() on failure, quit() and finalization.
        if self.job is not None:
            job, process = self.job, self.process_handle
            self.job = self.process_handle = None
            win.stop_job(job, process)


def startup_failure(error):
    if not isinstance(error, WebDriverException):
        return False
    message = (error.msg or "").lower()
    if any(text in message for text in ("only supports chrome version", "current browser version",
                                       "version mismatch", "cannot find chrome binary",
                                       "invalid argument", "invalid capabilities")):
        return False
    if any(text in message for text in ("chrome failed to start", "devtoolsactiveport",
                                       "user data directory already in use",
                                       "user data directory is already in use",
                                       "profile is already in use", "profile already in use")):
        return True
    return isinstance(error, SessionNotCreatedException) and any(
        text in message for text in ("chrome instance exited", "chrome not reachable",
                                    "chrome crashed", "cannot connect to chrome",
                                    "failed to launch chrome", "chrome failed to launch")
    )


class BrowserLifecycle:
    def __init__(self, profile=None):
        self.profile = profile
        self.locked_profile = None
        self.owner = ExitStack()
        self.service = None

    def _lock(self):
        if self.profile and self.locked_profile is None:
            os.makedirs(self.profile, exist_ok=True)
            profile = win.canonical(self.profile)
            if win.kernel is not None:
                self.owner.enter_context(win.profile_lock(profile))
            self.locked_profile = profile

    def _open(self, options):
        self.service = JobService() if win.kernel is not None else Service()
        driver = None
        try:
            driver = webdriver.Chrome(options=options, service=self.service)
            if self.profile:
                driver.command_executor.set_timeout(300)
            return driver
        except BaseException:
            self.stop_driver(driver)
            raise

    def start(self, options):
        try:
            self._lock()
            if self.profile:
                options.add_argument(f"--user-data-dir={self.locked_profile}")
            try:
                return self._open(options)
            except WebDriverException as error:
                if not (win.kernel is not None and self.profile and startup_failure(error)):
                    if "only supports chrome version" in (error.msg or "").lower():
                        raise BrowserUnavailable("Версия ChromeDriver несовместима с Chrome.") from None
                    raise
            print("Не удалось запустить Chrome. Поиск оставшихся процессов браузера...")
            try:
                count = recover(self.locked_profile, options.binary_location, self.service.path)
            except BrowserUnavailable:
                raise
            except Exception as error:
                raise BrowserUnavailable(
                    f"Проверка оставшихся процессов не удалась ({type(error).__name__})."
                ) from None
            if not count:
                raise BrowserUnavailable("Принадлежность оставшихся процессов не подтверждена. Повтора не будет.")
            print(f"Завершено оставшихся процессов: {count}. Повторный запуск Chrome...")
            try:
                driver = self._open(options)
            except BrowserUnavailable:
                raise
            except Exception:
                raise BrowserUnavailable("Повторный запуск Chrome не удался.") from None
            print("Работа Chrome восстановлена.")
            return driver
        except BrowserUnavailable:
            raise
        except Exception as error:
            raise BrowserUnavailable(f"Браузер недоступен ({type(error).__name__}).") from None

    def stop_driver(self, driver):
        """Close the current session but retain ownership during manual login."""
        interrupted = isinstance(sys.exc_info()[1], KeyboardInterrupt)
        try:
            try:
                if driver is not None:
                    driver.quit()
            finally:
                if isinstance(self.service, JobService):
                    self.service.stop()
        except Exception as error:
            if interrupted:
                print("Ошибка при закрытии Chrome во время отмены.")
                raise KeyboardInterrupt from None
            if isinstance(error, BrowserUnavailable):
                raise
            raise BrowserUnavailable(f"Ошибка при закрытии Chrome ({type(error).__name__}).") from None

    def close(self, driver):
        try:
            self.stop_driver(driver)
        finally:
            self.owner.close()
            self.locked_profile = None
