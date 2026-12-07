import io
import zipfile

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase
from rest_framework.exceptions import ValidationError

from apps.core.uploads import safe_original_name, storage_name, validate_upload

def png(width=10, height=10):
    return (
        b"\x89PNG\r\n\x1a\n" + (13).to_bytes(4, "big") + b"IHDR"
        + width.to_bytes(4, "big") + height.to_bytes(4, "big") + b"\x08\x02\x00\x00\x00" + b"0" * 16
    )


def jpeg(width=10, height=10):
    sof = b"\xff\xc0" + (11).to_bytes(2, "big") + b"\x08" + height.to_bytes(2, "big") + width.to_bytes(2, "big") + b"\x01\x01\x11\x00"
    return b"\xff\xd8" + b"\xff\xe0" + (4).to_bytes(2, "big") + b"JF" + sof + b"\xff\xd9"


PNG = png()


def make_zip(members):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for member in members:
            archive.writestr(member, "x")
    return buffer.getvalue()


def upload(name, data):
    return SimpleUploadedFile(name, data)


class ValidateUploadTests(SimpleTestCase):
    def assertRejected(self, name, data, **kwargs):
        with self.assertRaises(ValidationError):
            validate_upload(upload(name, data), **kwargs)

    def test_valid_png_and_pdf(self):
        self.assertEqual(validate_upload(upload("rasm.png", PNG)), "rasm.png")
        validate_upload(upload("hujjat.pdf", b"%PDF-1.7 test"))

    def test_extension_must_match_content(self):
        self.assertRejected("rasm.png", b"%PDF-1.7 test")
        self.assertRejected("hujjat.pdf", PNG)

    def test_disallowed_extensions(self):
        self.assertRejected("a.svg", b"<svg onload=alert(1)/>")
        self.assertRejected("a.html", b"<html></html>")
        self.assertRejected("a.exe", b"MZ" + b"0" * 32)
        self.assertRejected("nomsiz", PNG)

    def test_dangerous_inner_extension(self):
        self.assertRejected("rasm.php.png", PNG)

    def test_empty_and_oversized(self):
        self.assertRejected("a.png", b"")
        self.assertRejected("a.png", PNG, max_size=10)

    def test_kind_restriction(self):
        self.assertRejected("hujjat.pdf", b"%PDF-1.7 test", kinds=("image",))

    def test_webp_needs_webp_marker(self):
        validate_upload(upload("a.webp", b"RIFF\x00\x00\x00\x00WEBPVP8 "))
        self.assertRejected("a.webp", b"RIFF\x00\x00\x00\x00WAVEfmt ")

    def test_office_files(self):
        good = make_zip(["[Content_Types].xml", "word/document.xml"])
        validate_upload(upload("a.docx", good))
        self.assertRejected("a.docx", b"PK\x03\x04 buzuq")
        self.assertRejected("a.docx", make_zip(["[Content_Types].xml"]))
        macro = make_zip(
            ["[Content_Types].xml", "word/document.xml", "word/vbaProject.bin"]
        )
        self.assertRejected("a.docx", macro)

    def test_file_position_is_reset(self):
        file = upload("a.png", PNG)
        validate_upload(file)
        self.assertEqual(file.read(), PNG)


class ContentSafetyTests(SimpleTestCase):
    def assertRejected(self, name, data):
        with self.assertRaises(ValidationError):
            validate_upload(upload(name, data))

    def test_valid_jpeg(self):
        self.assertEqual(validate_upload(upload("a.jpg", jpeg())), "a.jpg")

    def test_png_without_header_chunk_is_rejected(self):
        self.assertRejected("a.png", b"\x89PNG\r\n\x1a\n" + b"0" * 32)

    def test_pixel_bomb_is_rejected(self):
        self.assertRejected("a.png", png(60000, 60000))
        self.assertRejected("a.png", png(8000, 8000))  # 64 MP
        self.assertRejected("a.jpg", jpeg(60000, 60000))
        self.assertRejected("a.png", png(0, 10))

    def test_jpeg_without_frame_header_is_rejected(self):
        self.assertRejected("a.jpg", b"\xff\xd8\xff\xd9" + b"0" * 20)

    def test_script_hidden_in_image_is_rejected(self):
        self.assertRejected("a.png", png() + b"<?php system($_GET['x']); ?>")
        self.assertRejected("a.jpg", jpeg() + b"<script>alert(1)</script>")

    def test_pdf_with_active_content_is_rejected(self):
        self.assertRejected("a.pdf", b"%PDF-1.7 /OpenAction << /S /JavaScript /JS (x) >>")
        self.assertRejected("a.pdf", b"%PDF-1.7 /Launch /EmbeddedFile")
        validate_upload(upload("a.pdf", b"%PDF-1.7 /ABCDEF+Font /AAAA /JSON"))

    def test_office_zip_with_embedded_objects_is_rejected(self):
        base = ["[Content_Types].xml", "word/document.xml"]
        self.assertRejected("a.docx", make_zip(base + ["word/embeddings/oleObject1.bin"]))
        self.assertRejected("a.docx", make_zip(base + ["word/activeX/activeX1.xml"]))
        self.assertRejected("a.docx", make_zip(base + ["payload.exe"]))

    def test_encrypted_office_zip_is_rejected(self):
        data = bytearray(make_zip(["[Content_Types].xml", "word/document.xml"]))
        # mahalliy sarlavha (0x04034b50) va markaziy katalogda "shifrlangan" bayrog'ini o'rnatish
        for signature, offset in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):
            index = 0
            while (index := data.find(signature, index)) != -1:
                data[index + offset] |= 0x1
                index += 4
        self.assertRejected("a.docx", bytes(data))

    def test_zip_bomb_is_rejected(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("[Content_Types].xml", "x")
            archive.writestr("word/document.xml", "0" * (5 * 1024 * 1024))
        self.assertRejected("a.docx", buffer.getvalue())


class NamesTests(SimpleTestCase):
    def test_safe_original_name_strips_path(self):
        self.assertEqual(safe_original_name("../../etc/Foto.JPG"), "Foto.JPG")
        self.assertEqual(safe_original_name("C:\\x\\y.png"), "y.png")

    def test_storage_name_is_random_and_keeps_extension(self):
        first = storage_name("../Foto.JPG")
        self.assertTrue(first.startswith("uploads/") and first.endswith(".jpg"))
        self.assertNotIn("Foto", first)
        self.assertNotEqual(first, storage_name("../Foto.JPG"))

    def test_storage_name_rejects_bad_subdir(self):
        for subdir in ("../etc", "/abs", "a//b", "A b", ""):
            with self.assertRaises(ValueError):
                storage_name("a.png", subdir=subdir)
        self.assertTrue(storage_name("a.png", subdir="org_1/docs").startswith("org_1/docs/"))

    def test_storage_name_rejects_unknown_extension(self):
        with self.assertRaises(ValueError):
            storage_name("a.exe")
            