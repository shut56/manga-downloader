import re
import os
import questionary
from manga_downloader.downloaders.mangalib import MangaDown_MLib
from manga_downloader.downloaders.group import MangaDownGroup
from manga_downloader.exceptions import MangaDownloaderError
from questionary import Style
from manga_downloader.platforms.console_mode import quick_edit_disabled
from manga_downloader.batch.downloader import (
    M_LIB, H_LIB, GROUP_L, IMG_URLS, SERVICES, service, queue_path, run_queue
)

custom_style = Style([
    ('qmark', 'fg:#ff9d00 bold'),
    ('question', 'bold'),
    ('answer', 'fg:#00ff00 bold'),
    ('pointer', 'fg:#ff9d00 bold'),
    ('highlighted', 'fg:#ff9d00 bold'),
])

# -------------------------------------------------
# UI
# -------------------------------------------------

def clear():
    os.system("cls" if os.name == "nt" else "clear")

def title():
    print("=" * 60)
    print("        Manga Downloader")
    print("=" * 60)

def ask_url():
    return questionary.text(
        "Введите ссылку на мангу или путь к TXT-файлу:",
        style=custom_style,
        validate=lambda text:
        True if queue_path(text) or get_domain(text) in (M_LIB + H_LIB + GROUP_L)
        else "Данный сайт не поддерживается"
    ).ask()

def ask_format():
    result = questionary.select(
        "Выберите формат:",
        style=custom_style,
        choices=[
            "PDF",
            "CBZ",
            questionary.Choice("Только изображения", value="images")
        ]
    ).ask()
    return result.lower() if result else None

def ask_token():
    print("\nВведите токен")
    print("(если не нужен — просто Enter)")

    return input("> ").strip()

def ask_continue():
    return questionary.confirm(
        "Скачать ещё одну мангу?",
        style=custom_style
    ).ask()

# -------------------------------------------------
# Получение домена
# -------------------------------------------------

def get_domain(url):
    match = re.search(r'//([^/]+)/', url)

    if not match:
        return None

    return match.group(1)

# -------------------------------------------------
# Получение списка глав
# -------------------------------------------------

def get_chapters_mlib(loader):

    chapters = []

    for vol in loader.volumes:
        for ch in loader.volumes[vol]:
            chapters.append((vol, ch))

    return chapters

def get_chapters_group(loader):

    chapters = []

    for link in loader.links:

        try:
            vol, ch = link.split('/')[2:4]
            chapters.append((vol, ch))

        except Exception:
            pass

    return chapters

# -------------------------------------------------
# Выбор глав
# -------------------------------------------------

def select_chapters(chapters):
    choices = []

    for vol, ch in chapters:
        choices.append(
            f"Том {vol} Глава {ch}"
        )

    selected = questionary.checkbox(
        "Выберите главы:",
        style=custom_style,
        choices=choices
    ).ask()

    result = []

    for item in selected:
        parts = item.replace("Том ", "").replace(" Глава ", ":")
        vol, ch = parts.split(":")

        result.append((vol, ch))

    return result

# -------------------------------------------------
# Фильтрация MangaLib
# -------------------------------------------------

def filter_mlib(loader, selected):

    filtered = {}

    for vol, ch in selected:

        if vol not in filtered:
            filtered[vol] = []

        filtered[vol].append(ch)

    loader.volumes = filtered

# -------------------------------------------------
# Фильтрация Group
# -------------------------------------------------

def filter_group(loader, selected):

    selected_set = {
        f"{vol}:{ch}"
        for vol, ch in selected
    }

    loader.links = [
        link for link in loader.links
        if f"{link.split('/')[2]}:{link.split('/')[3]}"
        in selected_set
    ]

# -------------------------------------------------
# Запуск MangaLib
# -------------------------------------------------

def run_mlib(url, dom, img_url, api_url, site_id, fmt):

    # создаём объект
    loader = MangaDown_MLib(
        url,
        dom,
        img_url,
        fmt,
        api_url,
        site_id,
        auto_start=False
    )

    chapters = get_chapters_mlib(loader)

    selected = select_chapters(chapters)

    filter_mlib(loader, selected)

    print("\nЗапуск скачивания...")

    loader.start()

# -------------------------------------------------
# Запуск Group
# -------------------------------------------------

def run_group(url, dom, fmt):
    loader = MangaDownGroup(
        url,
        dom,
        fmt,
        auto_start=False
    )

    chapters = get_chapters_group(loader)

    selected = select_chapters(chapters)

    filter_group(loader, selected)

    print("\nЗапуск скачивания...")

    loader.start()

# -------------------------------------------------
# Основная логика
# -------------------------------------------------

def run():

    clear()
    title()

    while True:
        url = ask_url()
        if not url:
            raise KeyboardInterrupt
        path = queue_path(url)
        if path is None:
            break
        if run_queue(path, ask_format, ask_token, custom_style):
            return

    dom = get_domain(url)
    fmt = ask_format()
    if not fmt:
        raise KeyboardInterrupt

    name = service(dom)
    if name:
        image, api, site = SERVICES[name]
        run_mlib(url, dom, image, api, site, fmt)

    elif dom in GROUP_L:

        run_group(url, dom, fmt)

# -------------------------------------------------
# Entry Point
# -------------------------------------------------


@quick_edit_disabled()
def main():
    while True:

        try:
            run()

        except KeyboardInterrupt:
            print("\n\nВыход...")
            break

        except MangaDownloaderError as e:
            print(f"\nОшибка: {e}")

        except Exception as e:
            print(f"\nНеожиданная ошибка: {e}")

        if not ask_continue():
            break

    print("\nРабота завершена")
