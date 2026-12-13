"""Последовательная очередь. Состояние авторизации живёт только до конца запуска."""
import re
import sys
from itertools import count
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

from manga_downloader.batch.selection import select_batch
from manga_downloader.exceptions import BrowserUnavailable, DownloadError
from manga_downloader.utils import sanitize_filename
from manga_downloader.downloaders.group import MangaDownGroup
from manga_downloader.downloaders.mangalib import MangaDown_MLib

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
    folder = path.parent if path else Path.cwd()
    stem = path.stem if path else "manga"
    for index in count(1):
        suffix = "" if index == 1 else f"_{index}"
        target = folder / f"{stem}_retry{suffix}.txt"
        try:
            with target.open("x", encoding="utf-8", newline="\n") as out:
                out.writelines(url + "\n" for url in urls)
            return target.absolute()
        except FileExistsError:
            continue


class Operation:
    def __init__(self, token="", *, index=1):
        self.token = token
        self.index = index
        self.error = None
        self.login_requested = False

    def failed(self, message):
        if self.error is None:
            self.error = message

    def check(self):
        if self.error:
            raise DownloadError(self.error)

    @staticmethod
    def validate_component(value):
        if value is None or not str(value).strip(" .") or re.search(r'[\\/:*?"<>|\x00-\x1f]', str(value)):
            raise DownloadError("Недопустимое имя папки манги, тома или главы")

    @staticmethod
    def group_chapter(link):
        parts = link.split("/")
        if len(parts) < 4:
            raise DownloadError("Некорректная ссылка на главу")
        return parts[2], parts[3].split("?", 1)[0]

    def prepare(self, url, domain, fmt):
        name = service(domain)
        if name:
            image, api, site = SERVICES[name]
            loader = MangaDown_MLib(url, domain, image, fmt, api, site,
                                    auto_start=False, batch=self)
            chapters = ((vol, ch) for vol, numbers in loader.volumes.items() for ch in numbers)
        else:
            loader = MangaDownGroup(url, domain, fmt, auto_start=False, batch=self)
            chapters = (self.group_chapter(link) for link in loader.links)

        self.volumes = {}
        for volume, chapter in chapters:
            self.validate_component(volume)
            self.validate_component(chapter)
            self.volumes.setdefault(volume, {})[chapter] = None
        if not self.volumes:
            raise DownloadError("Нет доступных глав")
        self.title = loader.manga_name
        self.validate_component(sanitize_filename(self.title))
        self.loader = loader
        self.is_mlib = bool(name)

    def download(self, selected):
        filtered = {}
        for volume, chapters in self.volumes.items():
            for chapter in chapters:
                if (volume, chapter) in selected:
                    filtered.setdefault(volume, []).append(chapter)
        if self.is_mlib:
            self.loader.volumes = filtered
        else:
            self.loader.links = [
                link for link in self.loader.links if self.group_chapter(link) in selected
            ]
        self.archive_chapters = {}
        for vol, chapters in filtered.items():
            folder = f"vol{vol}" if self.is_mlib else str(vol)
            self.archive_chapters[folder] = {str(ch) for ch in chapters}
        self.loader.start()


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
    local = Path.cwd() / path
    if getattr(sys, "frozen", False):
        folder = Path(sys.executable).absolute().parent
    else:
        # Source runs used to look beside main.py in the repository root.
        source = Path(__file__).absolute().parents[2]
        if source.name != "src":
            return [local]
        folder = source.parent
    fallback = folder / path
    return [local] if local == fallback else [local, fallback]


def load_queue(source):
    path = source if isinstance(source, Path) else queue_path(source)
    if path is None:
        url = source.strip()
        domain = domain_of(url)
        if not domain:
            print("Недопустимая или неподдерживаемая ссылка.")
            return None
        return {url: domain}, [], None

    candidates = queue_candidates(path)
    for path in candidates:
        try:
            urls, invalid = read_queue(path)
            print(f"Файл очереди: {path}")
            return urls, invalid, path
        except FileNotFoundError:
            continue
        except UnicodeDecodeError:
            print(f"Неверная кодировка TXT-файла: {path}. Требуется UTF-8.")
            return None
        except (OSError, ValueError) as error:
            print(f"Не удалось прочитать TXT-файл {path}: {error}")
            return None
    print("TXT-файл не найден. Проверены пути:", *candidates, sep="\n")
    return None


def run_queue(source, ask_format, ask_token, style=None):
    queue = load_queue(source)
    if queue is None:
        return False

    urls, invalid, path = queue
    total = len(urls)
    if total > 1:
        print(f"Пакетное скачивание. Допустимых ссылок: {total}")
    if invalid:
        print("Недопустимые или неподдерживаемые ссылки в строках:", *invalid)
    if not total:
        print("Нет подходящих ссылок. Введите другую ссылку или путь.")
        return False

    tokens = {}
    failures = {}
    completed = set()
    skipped = set()
    prepared = {}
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
            prefix = f"[{index}/{total}] {url}" if total > 1 else url
            print(f"{prefix} — получение списка глав...")
            item = Operation(tokens.get(service(domain), ""), index=index)
            try:
                item.prepare(url, domain, fmt)
            except Exception as error:
                failures[url] = describe(error, tokens)
                print(f"{prefix} — ошибка: {failures[url]}")
            else:
                prepared[url] = item
            current = None

        selected = select_batch(prepared, total, style) if prepared else {}
        skipped = {url for url in prepared if not selected[url]}
        browser_error = None
        for index, url in enumerate(urls, 1):
            prefix = f"[{index}/{total}] {url}" if total > 1 else url
            if url in failures:
                status = "ошибка подготовки"
            elif url in skipped:
                status = "пропущено по выбору"
            elif browser_error and urls[url] in GROUP_L:
                failures[url] = browser_error
                status = "Chrome недоступен, ссылка оставлена для повтора"
            else:
                current = url
                print(f"\n{prefix} — скачивание...")
                try:
                    prepared[url].download(selected[url])
                except BrowserUnavailable as error:
                    browser_error = describe(error, tokens)
                    failures[url] = browser_error
                    status = f"ошибка — {browser_error}"
                except Exception as error:
                    failures[url] = describe(error, tokens)
                    status = f"ошибка — {failures[url]}"
                else:
                    completed.add(url)
                    status = "операция завершена"
                current = None
            print(f"{prefix} — {status}")
            if total > 1:
                print(f"Обработано: {index} из {total}")
    except KeyboardInterrupt:
        print("\nОчередь остановлена." if total > 1 else "\nСкачивание остановлено.")

    if total > 1:
        print(f"\nВсего ссылок: {total}. Завершено операций: {len(completed)}. "
              f"Пропущено по выбору: {len(skipped)}. Ошибок: {len(failures)}. Недопустимых строк: {len(invalid)}.")
    else:
        print(f"Завершено операций: {len(completed)}.")
    print("Полнота набора страниц не проверялась.")
    if total > 1:
        for url, message in failures.items():
            print(f"Ошибка: {url} — {message}")
    if invalid:
        print("Пропущены строки:", *invalid)
    if current:
        print(f"Прервано: {current}")
    retry = [url for url in urls if url not in completed and url not in skipped]
    for url in retry:
        if url != current and url not in failures:
            print(f"Не обработано: {url}")
    if retry:
        try:
            print("Файл для повтора:", save_retry(path, retry))
        except OSError as error:
            print(f"Не удалось сохранить файл для повтора: {error}")
    return True
