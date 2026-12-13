import os
import questionary
from manga_downloader.exceptions import MangaDownloaderError
from questionary import Style
from manga_downloader.platforms.console_mode import quick_edit_disabled
from manga_downloader.platforms.confirmation import confirmation_input
from manga_downloader.batch.downloader import domain_of, queue_path, run_queue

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
        True if queue_path(text) or domain_of(text.strip())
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
        style=custom_style,
        input=confirmation_input()
    ).ask()


def run():
    clear()
    title()

    while True:
        source = ask_url()
        if not source:
            raise KeyboardInterrupt
        if run_queue(source, ask_format, ask_token, custom_style):
            return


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
