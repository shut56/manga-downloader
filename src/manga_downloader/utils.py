import os
from urllib.parse import urljoin
import httplib2
import json
import math
from decimal import Decimal, InvalidOperation
import img2pdf
from tqdm import tqdm
import re
import zipfile
from PIL import Image
import tempfile
from manga_downloader.exceptions import DownloadError

def request_image(http, url, headers_for):
    """Пересчитываем права для каждого перехода с Cookie или Authorization."""
    remaining = httplib2.DEFAULT_MAX_REDIRECTS
    while True:
        headers = headers_for(url)
        if "Cookie" not in headers and "Authorization" not in headers:
            return http.request(url, headers=headers, redirections=remaining)
        # httplib2 может перенести Cookie на другой хост при перенаправлении.
        try:
            return http.request(url, headers=headers, redirections=0)
        except httplib2.RedirectLimit as error:
            if not remaining:
                raise
            if not error.response:
                # Для перехода из кэша httplib2 не сообщает адрес назначения.
                headers.pop("Cookie", None)
                headers.pop("Authorization", None)
                return http.request(url, headers=headers, redirections=remaining)
            location = error.response.get("location")
            if not location:
                raise
            url = urljoin(url, location)
            remaining -= 1


def selection():
    y = input("1 — PDF, 2 — CBZ, 3 — только изображения (по умолчанию PDF)")
    if y.lower() in ("images", "3", "i"):
        return "images"
    if y in ["CBZ", "cbz", "2", "c"]:
        return "cbz"
    else:
        return "pdf"

def authorization(session, my_cwd):
    """Авторизует пользователя с использованием cookies."""
    if 'cookies.json' in os.listdir(my_cwd):
        with open('cookies.json', 'r') as file:
            for c in json.load(file):
                session.cookies.set(c["name"], c["value"], domain=c.get("domain"))
            return session
    return None

def fix_image(image_path):
    try:
        img2pdf.convert(image_path)

    except Exception as e:
        print("Проблемный файл:", image_path)
        print(e)
        print("Чиним ...")
        img = Image.open(image_path).convert("RGB")

        tmp_dir = tempfile.gettempdir()
        fixed_path = os.path.join(
            tmp_dir,
            "fixed_" + os.path.basename(image_path).rsplit(".", 1)[0] + ".jpg"
        )

        img.save(fixed_path, "JPEG")
        return fixed_path

    return image_path

def convert_webp_to_jpg(image_path):
    img = Image.open(image_path).convert("RGB")

    temp_file = tempfile.NamedTemporaryFile(delete=False, suffix=".jpg")
    img.save(temp_file.name, "JPEG")

    return temp_file.name

def convert_output_file(my_cwd, manga_name, format, *, selected=None):
    if format == "images":
        print("Скачивание изображений завершено.")
        return

    print(f'Создание {format}')
    path = os.path.join(my_cwd, manga_name)

    # MangaLib also keeps extensions from page URLs. Pillow registers non-images too.
    image_extensions = {
        ".jpg", ".jpeg", ".png", ".svg", ".gif", ".webp",
        ".bmp", ".tif", ".tiff", ".avif",
    }
    image_extensions.update(
        ext for ext, codec in Image.registered_extensions().items()
        if Image.MIME.get(codec, "").startswith("image/")
    )
    volumes = sorted(
        name for name in os.listdir(path)
        if (selected is None or name in selected) and os.path.isdir(os.path.join(path, name))
    )
    for n in tqdm(volumes, desc=f'Прогресс создания {format}'):
        vol_path = os.path.join(path, n)
        chapters = []
        for name in sorted(os.listdir(vol_path)):
            if selected is not None and name not in selected[n]:
                continue
            if not os.path.isdir(os.path.join(vol_path, name)):
                continue
            # Keep the original float syntax check, but sort without rounding.
            try:
                number = Decimal(name) if math.isfinite(float(name)) else None
            except (ValueError, InvalidOperation):
                number = None
            if number is None:
                print(f"Пропуск главы с неизвестным номером: {os.path.join(vol_path, name)}")
                continue
            chapters.append((number, name))

        image_files = []
        for _, v in sorted(chapters):
            img_path = os.path.join(vol_path, v)
            pages = []
            for img in os.listdir(img_path):
                page_path = os.path.join(img_path, img)
                stem, ext = os.path.splitext(img)
                if ext.lower() not in image_extensions:
                    continue
                if not os.path.isfile(page_path):
                    continue
                match = re.search(r'\d+', stem)
                if not match:
                    print(f"Пропуск изображения без номера страницы: {page_path}")
                    continue
                pages.append((int(match.group()), page_path))
            image_files.extend(page for _, page in sorted(pages))

        if not image_files:
            continue

        if format == "cbz":
            build_cbz(image_files, path, n)
        else:
            build_pdf(image_files, path, n)

    print(f'Создание {format} завершено')

def build_cbz(image_files, path, n):
    out_name = os.path.join(path, f"{n}.cbz")
    total = len(image_files)
    digits = len(str(total))

    with zipfile.ZipFile(out_name, 'w', zipfile.ZIP_DEFLATED) as cbz:
        for index, image_path in enumerate(image_files, 1):
            ext = os.path.splitext(image_path)[1].lower()
            num = str(index).zfill(digits)

            if ext == ".webp":
                print("Найден webp, конвертация в jpg")
                converted_path = convert_webp_to_jpg(image_path)
                arcname = f"том {n} изображение {num}.jpg"
                cbz.write(converted_path, arcname)
            else:
                arcname = f"том {n} изображение {num}{ext}"
                cbz.write(image_path, arcname)

def build_pdf(image_files, path, n):
    fixed_images = []

    for img_path in image_files:
        fixed = fix_image(img_path)
        fixed_images.append(fixed)

    pdf_data = img2pdf.convert(fixed_images)

    with open(os.path.join(path, f"{n}.pdf"), "wb") as file:
        file.write(pdf_data)

def check_status(status_code):
    if status_code != 200:
        raise DownloadError(f"Server returned {status_code}")

def sanitize_filename(name):
    """Очищает имя от недопустимых символов."""
    return re.sub(r'[\\/:*?"<>|~]', '_', name)
