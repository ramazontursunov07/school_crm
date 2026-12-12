import io
import socket
import struct
import threading
from io import StringIO

from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, override_settings
from rest_framework.exceptions import ValidationError

from apps.core import antivirus
from apps.core.antivirus import AntivirusUnavailable, scan_upload
from apps.core.uploads import validate_upload

PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\n%%EOF"


class FakeClamd:
    """clamd o'rniga: INSTREAM/PING protokolini tushunadi, qabul qilgan baytlarni saqlaydi."""

    def __init__(self, reply=b"stream: OK\0", silent=False):
        self.reply, self.silent, self.received, self.commands = reply, silent, b"", []
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(5)
        self.port = self.sock.getsockname()[1]
        self.thread = threading.Thread(target=self.serve, daemon=True)
        self.thread.start()

    def read_exact(self, conn, n):
        data = b""
        while len(data) < n:
            part = conn.recv(n - len(data))
            if not part:
                break
            data += part
        return data

    def serve(self):
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            with conn:
                cmd = b""
                while not cmd.endswith(b"\0"):
                    ch = conn.recv(1)
                    if not ch:
                        break
                    cmd += ch
                self.commands.append(cmd)
                if cmd == b"zPING\0":
                    conn.sendall(b"PONG\0")
                    continue
                while True:
                    size = struct.unpack("!I", self.read_exact(conn, 4) or b"\0\0\0\0")[0]
                    if size == 0:
                        break
                    self.received += self.read_exact(conn, size)
                if not self.silent:
                    conn.sendall(self.reply)
                else:
                    threading.Event().wait(2)

    def close(self):
        try:
            self.sock.shutdown(socket.SHUT_RDWR)  # accept() da turgan oqimni uyg'otadi
        except OSError:
            pass
        self.sock.close()
        self.thread.join(timeout=2)


def f(data=PDF, name="a.pdf"):
    return SimpleUploadedFile(name, data)


class ScanTests(SimpleTestCase):
    def server(self, **kw):
        srv = FakeClamd(**kw)
        self.addCleanup(srv.close)
        return srv

    def test_disabled_does_not_connect(self):
        with override_settings(CLAMAV_HOST=""):
            scan_upload(f())  # xato yo'q

    def test_clean_file_passes_and_bytes_are_streamed_intact(self):
        srv = self.server()
        data = PDF + b"x" * 200_000  # bir necha bo'lak
        with override_settings(CLAMAV_HOST="127.0.0.1", CLAMAV_PORT=srv.port):
            scan_upload(f(data))
        self.assertEqual(srv.received, data)
        self.assertEqual(srv.commands, [b"zINSTREAM\0"])

    def test_infected_is_rejected(self):
        srv = self.server(reply=b"stream: Eicar-Test-Signature FOUND\0")
        with override_settings(CLAMAV_HOST="127.0.0.1", CLAMAV_PORT=srv.port):
            with self.assertRaises(ValidationError) as cm:
                scan_upload(f())
        self.assertIn("zararli", str(cm.exception.detail))

    def test_validate_upload_runs_scan_last(self):
        srv = self.server(reply=b"stream: Win.Test FOUND\0")
        with override_settings(CLAMAV_HOST="127.0.0.1", CLAMAV_PORT=srv.port):
            with self.assertRaises(ValidationError):
                validate_upload(f(), kinds=("document",))
        srv2 = self.server()
        with override_settings(CLAMAV_HOST="127.0.0.1", CLAMAV_PORT=srv2.port):
            self.assertEqual(validate_upload(f(), kinds=("document",)), "a.pdf")

    def test_cheap_checks_run_before_scan(self):
        srv = self.server()
        with override_settings(CLAMAV_HOST="127.0.0.1", CLAMAV_PORT=srv.port):
            with self.assertRaises(ValidationError):
                validate_upload(f(b"MZ not a pdf", "a.pdf"), kinds=("document",))
        self.assertEqual(srv.commands, [])  # clamd'ga umuman murojaat qilinmadi

    def test_unavailable_fail_open_logs_error(self):
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()  # port yopiq
        with override_settings(CLAMAV_HOST="127.0.0.1", CLAMAV_PORT=port, CLAMAV_REQUIRED=False):
            with self.assertLogs("apps.core.antivirus", "ERROR") as logs:
                scan_upload(f())
        self.assertNotIn("a.pdf", "".join(logs.output))

    def test_unavailable_required_gives_503(self):
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()
        with override_settings(CLAMAV_HOST="127.0.0.1", CLAMAV_PORT=port, CLAMAV_REQUIRED=True):
            with self.assertRaises(AntivirusUnavailable) as cm:
                scan_upload(f())
        self.assertEqual(cm.exception.status_code, 503)

    def test_error_reply_and_timeout_are_treated_as_unavailable(self):
        srv = self.server(reply=b"INSTREAM size limit exceeded. ERROR\0")
        with override_settings(CLAMAV_HOST="127.0.0.1", CLAMAV_PORT=srv.port, CLAMAV_REQUIRED=True):
            with self.assertRaises(AntivirusUnavailable):
                scan_upload(f())
        slow = self.server(silent=True)
        with override_settings(CLAMAV_HOST="127.0.0.1", CLAMAV_PORT=slow.port, CLAMAV_REQUIRED=True,
                               CLAMAV_TIMEOUT=0.3):
            with self.assertRaises(AntivirusUnavailable):
                scan_upload(f())

    def test_file_pointer_is_reset(self):
        srv = self.server()
        upload = f()
        with override_settings(CLAMAV_HOST="127.0.0.1", CLAMAV_PORT=srv.port):
            scan_upload(upload)
        self.assertEqual(upload.read(), PDF)

    def test_check_command(self):
        out = StringIO()
        with override_settings(CLAMAV_HOST=""):
            call_command("check_antivirus", stdout=out)
        self.assertIn("o'chiq", out.getvalue())
        srv = self.server()
        with override_settings(CLAMAV_HOST="127.0.0.1", CLAMAV_PORT=srv.port):
            call_command("check_antivirus", stdout=out)
            self.assertTrue(antivirus.ping())
        srv.close()
        with override_settings(CLAMAV_HOST="127.0.0.1", CLAMAV_PORT=srv.port):
            with self.assertRaises(CommandError):
                call_command("check_antivirus", stdout=io.StringIO())
                