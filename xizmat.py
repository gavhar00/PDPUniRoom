"""UniRoom botini fonda doimiy ishlatib turadigan nazoratchi.

    pythonw xizmat.py              nazoratchini ishga tushiradi (oynasiz)
    python  xizmat.py --status     holatini ko'rsatadi
    python  xizmat.py --stop       botni to'xtatadi
    python  xizmat.py --install    Windows yonganda avtomatik ishga tushadigan qiladi
    python  xizmat.py --uninstall  avtomatik ishga tushishni o'chiradi

Nazoratchi main.py ni alohida jarayon sifatida ishga tushiradi, u chiqargan hamma
yozuvni bot.log ga yozadi va bot to'xtab qolsa, qayta ishga tushiradi.
Odatda to'g'ridan-to'g'ri chaqirilmaydi: bot-yoqish.bat, bot-toxtatish.bat va
bot-holati.bat fayllari shu skriptdan foydalanadi.
"""
import argparse
import json
import logging
import os
import socket
import subprocess
import sys
import threading
import time
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any, Optional

BASE_DIR = Path(__file__).resolve().parent
LOG_FILE = BASE_DIR / "bot.log"
HOST = "127.0.0.1"
CONTROL_PORT = 47811            # nazoratchi bilan gaplashish uchun (faqat shu kompyuter ichida)
ALREADY_RUNNING_EXIT_CODE = 3   # main.py: bot boshqa oynada allaqachon ishlab turibdi
STARTUP_FILE_NAME = "UniRoom-bot.bat"
MIN_RESTART_DELAY = 10
MAX_RESTART_DELAY = 300

log = logging.getLogger("xizmat")


def _setup_log() -> None:
    handler = RotatingFileHandler(
        LOG_FILE, maxBytes=2_000_000, backupCount=2, encoding="utf-8"
    )
    handler.setFormatter(logging.Formatter("%(message)s"))
    log.addHandler(handler)
    log.setLevel(logging.INFO)


def _note(message: str) -> None:
    log.info("%s [xizmat] %s", datetime.now().strftime("%Y-%m-%d %H:%M:%S"), message)


def _bot_python() -> str:
    """Bot uchun konsolli python (pythonw emas) — shu virtual muhitdan."""
    name = "python.exe" if os.name == "nt" else "python"
    candidate = Path(sys.executable).with_name(name)
    return str(candidate if candidate.exists() else sys.executable)


class Supervisor:
    def __init__(self, script: Path) -> None:
        self.script = script
        self.child: Optional[subprocess.Popen] = None
        self.stopping = threading.Event()
        self.stop_acknowledged = threading.Event()
        self.lock = threading.Lock()
        self.state = "boshlanmoqda"
        self.since = ""
        self.restarts = 0
        self.last_exit: Optional[int] = None

    # --- bot jarayoni --------------------------------------------------------
    def _start_child(self) -> subprocess.Popen:
        env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1", PYTHONUNBUFFERED="1")
        child = subprocess.Popen(
            [_bot_python(), "-u", str(self.script)],
            cwd=str(BASE_DIR),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        threading.Thread(target=self._copy_output, args=(child,), daemon=True).start()
        return child

    @staticmethod
    def _copy_output(child: subprocess.Popen) -> None:
        assert child.stdout is not None
        for line in child.stdout:
            log.info("%s", line.rstrip())

    def run(self) -> None:
        quick_failures = 0
        while not self.stopping.is_set():
            started = time.monotonic()
            with self.lock:
                self.child = self._start_child()
                self.state = "ishlayapti"
                self.since = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            _note(f"bot ishga tushdi (PID {self.child.pid})")
            code = self.child.wait()
            if self.stopping.is_set():
                break
            ran = time.monotonic() - started
            if code == ALREADY_RUNNING_EXIT_CODE:
                delay = 60
                reason = "bot boshqa oynada ishlab turibdi; 60 soniyadan keyin qayta tekshiriladi"
            else:
                quick_failures = 0 if ran >= 60 else quick_failures + 1
                delay = min(MIN_RESTART_DELAY * 2 ** max(quick_failures - 1, 0), MAX_RESTART_DELAY)
                reason = f"bot to'xtadi (kod {code}); {delay} soniyadan keyin qayta ishga tushadi"
            with self.lock:
                self.child = None
                self.last_exit = code
                self.restarts += 1
                self.state = "kutmoqda"
                self.since = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            _note(reason)
            self.stopping.wait(delay)
        _note("nazoratchi to'xtadi")

    def stop(self) -> None:
        self.stopping.set()
        with self.lock:
            child = self.child
        if child is not None and child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=10)
            except subprocess.TimeoutExpired:
                child.kill()

    def status(self) -> dict[str, Any]:
        with self.lock:
            return {
                "state": self.state,
                "pid": self.child.pid if self.child else None,
                "since": self.since,
                "restarts": self.restarts,
                "last_exit": self.last_exit,
            }

    # --- boshqaruv (faqat 127.0.0.1) ------------------------------------------
    def serve(self, server: socket.socket) -> None:
        while not self.stopping.is_set():
            try:
                conn, _ = server.accept()
            except OSError:
                return
            with conn:
                try:
                    conn.settimeout(3)
                    command = conn.recv(64).decode("ascii", "replace").strip()
                    if command == "stop":
                        self.stop()
                        reply = {"ok": True}
                    else:
                        reply = self.status()
                    conn.sendall((json.dumps(reply) + "\n").encode("utf-8"))
                    # Ulanishni mijoz yopishini kutamiz: port band bo'lib qolmaydi.
                    conn.recv(16)
                except OSError:
                    pass
                finally:
                    if self.stopping.is_set():
                        self.stop_acknowledged.set()


def _listen() -> Optional[socket.socket]:
    """Boshqaruv portini egallaydi. Band bo'lsa (nazoratchi allaqachon ishlayapti) None."""
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if os.name == "nt":
        server.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    else:
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        server.bind((HOST, CONTROL_PORT))
        server.listen(5)
    except OSError:
        server.close()
        return None
    return server


def ask(command: str, timeout: float = 15.0) -> Optional[dict[str, Any]]:
    """Ishlab turgan nazoratchiga buyruq yuboradi. Ishlamayotgan bo'lsa None."""
    try:
        with socket.create_connection((HOST, CONTROL_PORT), timeout=2) as conn:
            conn.settimeout(timeout)
            conn.sendall((command + "\n").encode("ascii"))
            data = b""
            while not data.endswith(b"\n"):
                chunk = conn.recv(4096)
                if not chunk:
                    break
                data += chunk
        return json.loads(data.decode("utf-8")) if data.strip() else None
    except (OSError, ValueError):
        return None


def run_supervisor(script: Path) -> int:
    _setup_log()
    server = None
    for _ in range(15):  # port endigina bo'shagan bo'lishi mumkin — biroz kutamiz
        server = _listen()
        if server is not None or ask("status", timeout=3) is not None:
            break
        time.sleep(2)
    if server is None:
        return 0  # nazoratchi allaqachon ishlab turibdi
    supervisor = Supervisor(script)
    threading.Thread(target=supervisor.serve, args=(server,), daemon=True).start()
    try:
        supervisor.run()
    except Exception:  # noqa: BLE001 — oynasiz rejimda xato faqat jurnalda ko'rinadi
        log.exception("nazoratchida kutilmagan xato")
        supervisor.stop()
        return 1
    finally:
        supervisor.stop_acknowledged.wait(5)  # «stop» ga javob yetib borsin
        server.close()
    return 0


# --- buyruqlar (konsoldan) ----------------------------------------------------
def _log_tail(lines: int = 8) -> list[str]:
    try:
        text = LOG_FILE.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    return text.splitlines()[-lines:]


def show_status(wait: bool) -> int:
    status = ask("status")
    if wait:
        deadline = time.monotonic() + 15
        while status is None and time.monotonic() < deadline:
            time.sleep(1)
            status = ask("status")
        if status is not None:
            time.sleep(4)  # bot darhol to'xtab qolmaganiga ishonch hosil qilamiz
            status = ask("status") or status
    if status is None:
        print("Bot fonda ISHLAMAYAPTI. Yoqish: bot-yoqish.bat")
        return 1
    if status["state"] == "ishlayapti":
        print(f"Bot fonda ISHLAYAPTI (PID {status['pid']}), {status['since']} dan beri.")
    elif status["last_exit"] == ALREADY_RUNNING_EXIT_CODE:
        print("Bot BOSHQA OYNADA ishlab turibdi (python main.py). O'sha oyna yopilsa, "
              "fondagi nazoratchi bir daqiqa ichida botni o'zi ishga tushiradi.")
    else:
        print(f"Bot hozir ISHLAMAYAPTI (oxirgi chiqish kodi {status['last_exit']}); "
              "nazoratchi uni o'zi qayta ishga tushiradi. Sababi pastdagi yozuvlarda.")
    print(f"Qayta ishga tushishlar soni: {status['restarts']}")
    tail = _log_tail()
    if tail:
        print(f"\nOxirgi yozuvlar ({LOG_FILE.name}):")
        for line in tail:
            print("  " + line)
    return 0 if status["state"] == "ishlayapti" else 2


def stop_bot() -> int:
    if ask("stop", timeout=20) is None:
        print("Bot fonda ishlamayapti - to'xtatadigan narsa yo'q.")
        return 1
    print("Bot to'xtatildi.")
    return 0


def _startup_dir() -> Optional[Path]:
    override = os.environ.get("UNIROOM_STARTUP_DIR")
    if override:
        return Path(override)
    appdata = os.environ.get("APPDATA")
    if os.name != "nt" or not appdata:
        return None
    return Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"


def install_autostart() -> int:
    folder = _startup_dir()
    if folder is None or not folder.is_dir():
        print("Avtomatik ishga tushirish papkasi topilmadi (bu buyruq Windows uchun).")
        return 1
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    line = f'@start "" "{pythonw}" "{BASE_DIR / "xizmat.py"}"\r\n'
    (folder / STARTUP_FILE_NAME).write_bytes(line.encode("oem" if os.name == "nt" else "utf-8"))
    print("Windows yonganda bot o'zi ishga tushadigan qilindi.")
    return 0


def uninstall_autostart() -> int:
    folder = _startup_dir()
    target = folder / STARTUP_FILE_NAME if folder else None
    if target is not None and target.exists():
        target.unlink()
        print("Avtomatik ishga tushish o'chirildi.")
    else:
        print("Avtomatik ishga tushish yoqilmagan edi.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="UniRoom botini fonda ishlatish")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--status", action="store_true")
    group.add_argument("--stop", action="store_true")
    group.add_argument("--install", action="store_true")
    group.add_argument("--uninstall", action="store_true")
    parser.add_argument("--wait", action="store_true", help="--status: ishga tushishini kutadi")
    parser.add_argument("--script", default=str(BASE_DIR / "main.py"), help=argparse.SUPPRESS)
    args = parser.parse_args()

    if hasattr(sys.stdout, "reconfigure") and sys.stdout is not None:
        sys.stdout.reconfigure(errors="replace")
    if args.status:
        return show_status(args.wait)
    if args.stop:
        return stop_bot()
    if args.install:
        return install_autostart()
    if args.uninstall:
        return uninstall_autostart()
    return run_supervisor(Path(args.script))


if __name__ == "__main__":
    sys.exit(main())
