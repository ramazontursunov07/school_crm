"""Yuklanadigan fayllarni tekshirish.

Foydalanuvchi aytgan `Content-Type` va fayl nomiga ishonilmaydi: kengaytma
ruxsat etilgan ro'yxatda bo'lishi va faylning boshidagi baytlar (signatura)
kengaytmaga mos kelishi kerak. Faylni diskka saqlashda asl nom ishlatilmaydi:
`storage_name()` tasodifiy nom beradi (path traversal va ustiga yozishdan
himoya).

Ishlatish (serializer yoki view ichida)::

    validate_upload(request.FILES["file"], kinds=("image", "document"))
    path = default_storage.save(storage_name(file.name), file)

Qo'shimcha himoya: PNG/JPEG o'lchamlari o'qiladi (juda katta "piksel-bomba" rad etiladi);
rasm ichiga yashirilgan skript/PHP kodi (polyglot) rad etiladi; PDF'da avtomatik ishga
tushadigan JavaScript/Launch/OpenAction rad etiladi; docx/xlsx ichida shifrlangan yozuv,
OLE/ActiveX obyektlari, ichki arxivlar va zip-bomba rad etiladi.

Cheklov: rasm to'liq dekodlanmaydi (Pillow yo'q); PDF tekshiruvi oddiy belgilar bo'yicha
(obfuskatsiyalangan PDF'ni to'liq ushlamaydi). Antivirus: `apps/core/antivirus.py` (ClamAV, ixtiyoriy).
Fayllarni foydalanuvchilarga qaytarishda `Content-Disposition: attachment` va
`X-Content-Type-Options: nosniff` ishlatilsin.
"""

import os
import re
import uuid
import zipfile

from rest_framework.exceptions import ValidationError

from .antivirus import scan_upload

MAX_FILE_SIZE = 5 * 1024 * 1024  # 5 MB
MAX_FILENAME_LENGTH = 150
# Zip ichidagi (docx/xlsx) umumiy hajm va fayllar soni: zip-bomba himoyasi
MAX_ZIP_UNCOMPRESSED = 50 * 1024 * 1024
MAX_ZIP_ENTRIES = 1000
MAX_ZIP_RATIO = 200  # siqish nisbati bundan katta bo'lsa zip-bomba
MAX_IMAGE_PIXELS = 40_000_000  # ~40 megapiksel
MAX_IMAGE_SIDE = 12_000
_SUBDIR = re.compile(r"^[a-z0-9_]+(/[a-z0-9_]+)*$")
# Rasm ichida bo'lmasligi kerak bo'lgan belgilar (skript yashirilgan rasm)
_ACTIVE_IN_IMAGE = (b"<?php", b"<script")
# PDF'da avtomatik bajariladigan/tashqi narsalar
_ACTIVE_IN_PDF = re.compile(
    rb"/(JavaScript|JS|Launch|OpenAction|EmbeddedFile|RichMedia)(?![A-Za-z0-9])"
)
# Office zip ichida bo'lmasligi kerak (nomning oxiri yoki bo'lagi)
_OFFICE_FORBIDDEN_PARTS = ("vbaproject.bin", "/activex/", "/embeddings/", "oleobject")
_OFFICE_FORBIDDEN_SUFFIX = (".exe", ".dll", ".bat", ".js", ".vbs", ".zip", ".jar", ".ps1", ".sh")

# Nom ichida uchrasa rad etiladigan kengaytmalar (masalan `rasm.php.jpg`)
DANGEROUS_EXTENSIONS = frozenset(
    {
        ".php", ".phtml", ".py", ".pyc", ".js", ".mjs", ".html", ".htm", ".svg",
        ".exe", ".dll", ".bat", ".cmd", ".com", ".msi", ".sh", ".ps1", ".vbs",
        ".jar", ".jsp", ".asp", ".aspx", ".cgi", ".pl", ".rb", ".scr", ".lnk",
    }
)

_ZIP = (b"PK\x03\x04",)
# kengaytma -> (tur, signaturalar)
SIGNATURES = {
    ".jpg": ("image", (b"\xff\xd8\xff",)),
    ".jpeg": ("image", (b"\xff\xd8\xff",)),
    ".png": ("image", (b"\x89PNG\r\n\x1a\n",)),
    ".webp": ("image", (b"RIFF",)),  # qo'shimcha: 8-11 baytlar `WEBP`
    ".pdf": ("document", (b"%PDF-",)),
    ".docx": ("document", _ZIP),
    ".xlsx": ("document", _ZIP),
}
_OFFICE_REQUIRED = {
    ".docx": "word/document.xml",
    ".xlsx": "xl/workbook.xml",
}

_HEADER_SIZE = 16


def _fail(message):
    raise ValidationError({"file": [message]})


def safe_original_name(name):
    """Faqat ko'rsatish uchun tozalangan nom (diskka yozish uchun emas)."""
    name = os.path.basename((name or "").replace("\\", "/"))
    name = re.sub(r"[\x00-\x1f\x7f]", "", name).strip()
    return name[:MAX_FILENAME_LENGTH]


def storage_name(original_name, subdir="uploads"):
    """Diskka yozish uchun tasodifiy nom. Kengaytma ro'yxatdan olinadi."""
    ext = os.path.splitext(safe_original_name(original_name))[1].lower()
    if ext not in SIGNATURES:
        raise ValueError("Ruxsat etilmagan kengaytma.")
    if not _SUBDIR.match(subdir):
        raise ValueError("Papka nomi noto'g'ri.")
    return f"{subdir}/{uuid.uuid4().hex}{ext}"


def validate_upload(file, *, kinds=("image", "document"), max_size=MAX_FILE_SIZE):
    """Faylni tekshiradi. Xato bo'lsa DRF ValidationError ko'taradi.

    `kinds`: ruxsat etilgan turlar ("image", "document")."""
    if file is None:
        _fail("Fayl yuborilmadi.")
    name = file.name or ""
    if "\x00" in name or len(name) > 255:
        _fail("Fayl nomi noto'g'ri.")
    clean_name = safe_original_name(name)
    if not clean_name:
        _fail("Fayl nomi noto'g'ri.")

    root, ext = os.path.splitext(clean_name.lower())
    entry = SIGNATURES.get(ext)
    if entry is None or entry[0] not in kinds:
        _fail("Bu turdagi faylni yuklab bo'lmaydi.")
    # `a.php.jpg` kabi nomlar: ichki kengaytma xavfli bo'lsa rad etiladi
    inner = {e.lower() for e in re.findall(r"\.[a-z0-9]+", root)}
    if inner & DANGEROUS_EXTENSIONS:
        _fail("Fayl nomi shubhali.")

    size = getattr(file, "size", None)
    if size is None or size <= 0:
        _fail("Fayl bo'sh.")
    if size > max_size:
        _fail(f"Fayl hajmi {max_size // (1024 * 1024)} MB dan oshmasin.")

    file.seek(0)
    header = file.read(_HEADER_SIZE)
    file.seek(0)
    if not any(header.startswith(sig) for sig in entry[1]):
        _fail("Fayl tarkibi kengaytmasiga mos emas.")
    if ext == ".webp" and header[8:12] != b"WEBP":
        _fail("Fayl tarkibi kengaytmasiga mos emas.")
    if ext in _OFFICE_REQUIRED:
        _check_office_zip(file, _OFFICE_REQUIRED[ext])
    elif entry[0] == "image":
        _check_image(file, ext)
    elif ext == ".pdf":
        _check_pdf(file)
    scan_upload(file)  # oxirida: avval arzon tekshiruvlar, keyin antivirus
    return clean_name


def _read_all(file):
    file.seek(0)
    data = file.read()
    file.seek(0)
    return data


def _check_dimensions(width, height):
    if width <= 0 or height <= 0:
        _fail("Rasm o'lchami noto'g'ri.")
    if width > MAX_IMAGE_SIDE or height > MAX_IMAGE_SIDE or width * height > MAX_IMAGE_PIXELS:
        _fail("Rasm o'lchami juda katta.")


def _png_size(data):
    # signatura(8) + uzunlik(4) + "IHDR"(4) + kenglik(4) + balandlik(4)
    if len(data) < 24 or data[12:16] != b"IHDR":
        _fail("Fayl tarkibi kengaytmasiga mos emas.")
    return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")


def _jpeg_size(data):
    pos, end = 2, len(data)
    while pos + 4 <= end:
        if data[pos] != 0xFF:
            pos += 1
            continue
        marker = data[pos + 1]
        if marker == 0xFF:  # to'ldiruvchi bayt
            pos += 1
            continue
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            pos += 2
            continue
        length = int.from_bytes(data[pos + 2 : pos + 4], "big")
        if marker in range(0xC0, 0xD0) and marker not in (0xC4, 0xC8, 0xCC):
            if pos + 9 > end:
                break
            return (
                int.from_bytes(data[pos + 7 : pos + 9], "big"),
                int.from_bytes(data[pos + 5 : pos + 7], "big"),
            )
        if length < 2:
            break
        pos += 2 + length
    _fail("Fayl tarkibi kengaytmasiga mos emas.")


def _check_image(file, ext):
    data = _read_all(file)
    lowered = data.lower()
    if any(token in lowered for token in _ACTIVE_IN_IMAGE):
        _fail("Rasm ichida shubhali kod topildi.")
    if ext == ".png":
        _check_dimensions(*_png_size(data))
    elif ext in (".jpg", ".jpeg"):
        _check_dimensions(*_jpeg_size(data))


def _check_pdf(file):
    data = _read_all(file)
    if _ACTIVE_IN_PDF.search(data):
        _fail("PDF ichida faol kontent (skript) bor.")


def _check_office_zip(file, required_member):
    try:
        with zipfile.ZipFile(file) as archive:
            infos = archive.infolist()
            names = {info.filename for info in infos}
            if len(infos) > MAX_ZIP_ENTRIES:
                _fail("Fayl tarkibi noto'g'ri.")
            if sum(info.file_size for info in infos) > MAX_ZIP_UNCOMPRESSED:
                _fail("Fayl tarkibi noto'g'ri.")
            if required_member not in names or "[Content_Types].xml" not in names:
                _fail("Fayl tarkibi kengaytmasiga mos emas.")
            # Makro (VBA) saqlaydigan fayllar rad etiladi
            if any(n.lower().endswith("vbaproject.bin") for n in names):
                _fail("Makroli fayllar qabul qilinmaydi.")
            if any(info.flag_bits & 0x1 for info in infos):
                _fail("Shifrlangan fayllar qabul qilinmaydi.")
            for info in infos:
                low = "/" + info.filename.lower()
                if any(part in low for part in _OFFICE_FORBIDDEN_PARTS) or low.endswith(
                    _OFFICE_FORBIDDEN_SUFFIX
                ):
                    _fail("Faylda ruxsat etilmagan ichki obyekt bor.")
                if info.compress_size and info.file_size / info.compress_size > MAX_ZIP_RATIO:
                    _fail("Fayl tarkibi noto'g'ri.")
            if any(n.startswith(("/", "\\")) or ".." in n.split("/") for n in names):
                _fail("Fayl tarkibi noto'g'ri.")
    except zipfile.BadZipFile:
        _fail("Fayl buzilgan.")
    finally:
        file.seek(0)
