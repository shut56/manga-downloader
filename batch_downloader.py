"""Последовательная очередь. Состояние авторизации живёт только до конца запуска."""
import re
import sys
from itertools import count
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

import httplib2

from exceptions import DownloadError
from utils import sanitize_filename
from mangadown_group import MangaDownGroup
from mangadown_mlib import MangaDown_MLib

M_LIB = ["mangalib.me", "mangalib.org"]
H_LIB = ["hentailib.me"]
IMG_URLS = ["img3.cdnlibs.org", "img3h.hentaicdn.org"]
GROUP_L = ["web.usagi.one", "1.seimanga.me", "a.zazaza.me"]
SERVICES = {
    "MangaLib": (IMG_URLS[0], "https://api.cdnlibs.org/api/manga", "1"),
    "HentaiLib": (IMG_URLS[1], "https://hapi.hentaicdn.org/api/manga", "4"),
}
SECRET = re.compile(r"token|cookie|password|authorization|session|api[_-]?key|^auth$|^d$", re.I)


def service(domain):
    if domain in M_LIB:
        return "MangaLib"
    if domain in H_LIB:
        return "HentaiLib"


def queue_path(value):
    value = value.strip()
    if value[:1] in ('"', "'") and value.endswith(value[0]):
        value = value[1:-1]
    if value.lower().endswith(".txt") and "://" not in value:
        return Path(value)


def domain_of(url):
    try:
        parts = urlsplit(url)
        if (parts.scheme in ("http", "https")
                and parts.hostname in M_LIB + H_LIB + GROUP_L
                and parts.netloc.lower() == parts.hostname
                and parts.path.strip("/")
                and not re.search(r"[\s\\\x00-\x1f\x7f]", url)
                and not any(SECRET.search(key) for data in (parts.query, parts.fragment)
                            for key, _ in parse_qsl(data, keep_blank_values=True))):
            return parts.hostname
    except ValueError:
        return None


def read_queue(path):
    urls = {}
    invalid = []
    with path.open(encoding="utf-8-sig") as source:
        for number, line in enumerate(source, 1):
            url = line.strip()
            if not url or url.startswith("#"):
                continue
            domain = domain_of(url)
            if domain:
                urls[url] = domain
            else:
                invalid.append(number)
    return urls, invalid


def save_retry(path, urls):
    for index in count(1):
        suffix = "" if index == 1 else f"_{index}"
        target = path.with_name(f"{path.stem}_retry{suffix}.txt")
        try:
            with target.open("x", encoding="utf-8", newline="\n") as out:
                out.writelines(url + "\n" for url in urls)
            return target.absolute()
        except FileExistsError:
            continue


class ImageClient(httplib2.Http):
    """Проверяем адрес и при повторном вызове request из-за редиректа."""

    def __init__(self, host):
        super().__init__(".cache")
        self.host = host

    def request(self, uri, method="GET", body=None, headers=None, **kwargs):
        parts = urlsplit(uri)
        if parts.scheme != "https" or parts.netloc.lower() != self.host:
            headers = {k: v for k, v in (headers or {}).items()
                       if k.lower() not in ("cookie", "authorization", "referer")}
        return super().request(uri, method, body, headers, **kwargs)


class Operation:
    def __init__(self, token=""):
        self.token = token
        self.error = None
        self.login_requested = False
        self.client = None

    def http(self, host):
        if self.client is None:
            self.client = ImageClient(host)
        return self.client

    def failed(self, message):
        if self.error is None:
            self.error = message

    def check(self):
        if self.error:
            raise DownloadError(self.error)

    @staticmethod
    def validate_component(value):
        if not str(value).strip(" .") or re.search(r'[\\/:*?"<>|\x00-\x1f]', str(value)):
            raise DownloadError("Недопустимое имя папки манги, тома или главы")

    def download(self, url, domain, fmt):
        try:
            name = service(domain)
            if name:
                image, api, site = SERVICES[name]
                loader = MangaDown_MLib(url, domain, image, fmt, api, site,
                                        auto_start=False, batch=self)
                available = any(loader.volumes.values())
                for volume, chapters in loader.volumes.items():
                    self.validate_component(volume)
                    for chapter in chapters:
                        self.validate_component(chapter)
            else:
                loader = MangaDownGroup(url, domain, fmt, auto_start=False, batch=self)
                available = loader.links
            if not available:
                raise DownloadError("Нет доступных глав")
            self.validate_component(sanitize_filename(loader.manga_name))
            loader.start()
        finally:
            if self.client is not None:
                self.client.close()


def describe(error, tokens):
    message = str(error)
    for token in tokens.values():
        if token:
            message = message.replace(token, "***")
    message = re.sub(r"(?i)(cookie|authorization|bearer|token)\b.*", "***", message)
    message = re.sub(r"\?[^\s]*", "?...", message)
    return f"{type(error).__name__}: {message}"


def queue_candidates(path):
    if path.is_absolute():
        return [path]
    program = sys.executable if getattr(sys, "frozen", False) else __file__
    local = Path.cwd() / path
    fallback = Path(program).absolute().parent / path
    return [local] if local == fallback else [local, fallback]


def run_queue(path, ask_format, ask_token):
    candidates = queue_candidates(path)
    for path in candidates:
        try:
            urls, invalid = read_queue(path)
            break
        except FileNotFoundError:
            continue
        except UnicodeDecodeError:
            print(f"Неверная кодировка TXT-файла: {path}. Требуется UTF-8.")
            return False
        except (OSError, ValueError) as error:
            print(f"Не удалось прочитать TXT-файл {path}: {error}")
            return False
    else:
        print("TXT-файл не найден. Проверены пути:", *candidates, sep="\n")
        return False

    print(f"Файл очереди: {path}")
    total = len(urls)
    print(f"Пакетное скачивание. Допустимых ссылок: {total}")
    if invalid:
        print("Недопустимые или неподдерживаемые ссылки в строках:", *invalid)
    if not total:
        print("Нет подходящих ссылок. Введите другую ссылку или путь.")
        return False

    tokens = {}
    failures = {}
    completed = set()
    current = None
    try:
        fmt = ask_format()
        if not fmt:
            raise KeyboardInterrupt
        for domain in urls.values():
            name = service(domain)
            if name and name not in tokens:
                print(f"\nАвторизация {name}")
                tokens[name] = ask_token()
        for index, (url, domain) in enumerate(urls.items(), 1):
            current = url
            prefix = f"[{index}/{total}] {url}"
            print(f"\n{prefix} — скачивание...")
            try:
                Operation(tokens.get(service(domain), "")).download(url, domain, fmt)
            except Exception as error:
                failures[url] = describe(error, tokens)
                status = f"ошибка — {failures[url]}"
            else:
                completed.add(url)
                status = "операция завершена"
            current = None
            print(f"{prefix} — {status}\nОбработано: {index} из {total}")
    except KeyboardInterrupt:
        print("\nОчередь остановлена.")

    print(f"\nВсего ссылок: {total}. Завершено операций: {len(completed)}. "
          f"Ошибок: {len(failures)}. Недопустимых строк: {len(invalid)}.")
    print("Полнота набора страниц не проверялась.")
    for url, message in failures.items():
        print(f"Ошибка: {url} — {message}")
    if invalid:
        print("Пропущены строки:", *invalid)
    if current:
        print(f"Прервано: {current}")
    retry = [url for url in urls if url not in completed]
    for url in retry:
        if url != current and url not in failures:
            print(f"Не обработано: {url}")
    if retry:
        try:
            print("Файл для повтора:", save_retry(path, retry))
        except OSError as error:
            print(f"Не удалось сохранить файл для повтора: {error}")
    return True
