"""Laptop işçisinin güç yönetimi: arka plan modu, ısı molası, akıllı kapanma, uyku engeli, şarj uyarısı.

İşçi her adımdan önce `hold()`'a sorar. Isı molasında ve kapanma saatinde yeni adım başlamaz,
o anki parça biter. Arka plan modunda tam ekran oyun veya listedeki ağır bir program açılınca
o anki parça da kesilir ve ekran kartı boşaltılır; kesilen parça sonra baştan üretilir. Kapanma Windows'un 60 saniyelik `shutdown` sayacıyla yapılır, iptal edilebilir.
"""

import ctypes
import logging
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta

log = logging.getLogger("videostudio.power")

WINDOWS = sys.platform == "win32"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
BELOW_NORMAL = 0x00004000
ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001
# SHQueryUserNotificationState 3: tam ekran Direct3D (oyun). 2 ("meşgul") ekranı kaplayan sıradan
# pencerelerde de dönüyor, üretimi boşuna durdurur; çerçevesiz pencere oyunları listeyle yakalanır.
FULLSCREEN_STATES = {3}
SHUTDOWN_DELAY = 60
APP_CHECK_SECONDS = 5.0

clock = time.time  # testler değiştirir
local_now = datetime.now


def _run(args: list[str]) -> None:
    """Testler bu fonksiyonu değiştirir; gerçek `shutdown` asla testte çalışmaz."""
    subprocess.run(args, capture_output=True, creationflags=NO_WINDOW)


_lock = threading.Lock()
_background = False
_heavy_apps: set[str] = set()
_break_every = 0
_break_minutes = 0.0
_clips = 0
_break_until = 0.0
_worked = False
_stopping = False
_shutdown_at = 0.0
_shutdown_reason = ""
_last_check: datetime | None = None
_apps_cache: tuple[float, str] = (0.0, "")
_released = False
_awake = False
_reason = ""


def reset() -> None:
    global _background, _heavy_apps, _break_every, _break_minutes, _clips, _break_until, _worked
    global _stopping, _shutdown_at, _shutdown_reason, _last_check, _apps_cache, _released, _reason
    with _lock:
        _background, _heavy_apps = False, set()
        _break_every, _break_minutes, _clips, _break_until = 0, 0.0, 0, 0.0
        _worked, _stopping, _shutdown_at, _shutdown_reason = False, False, 0.0, ""
        _last_check, _apps_cache, _released, _reason = None, (0.0, ""), False, ""


def _int(value: str, default: int) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


def configure(settings: dict[str, str]) -> None:
    global _background, _heavy_apps, _break_every, _break_minutes
    with _lock:
        _background = settings.get("background_mode") == "true"
        _heavy_apps = {a.strip().lower() for a in settings.get("heavy_apps", "").split(",") if a.strip()}
        _break_every = max(_int(settings.get("thermal_break_every", "0"), 0), 0)
        _break_minutes = max(_int(settings.get("thermal_break_minutes", "0"), 0), 0)


def creationflags(base: int = NO_WINDOW) -> int:
    """Arka plan modunda motor ve FFmpeg süreçleri düşük öncelikle açılır."""
    return base | BELOW_NORMAL if _background and WINDOWS else base


def lower_priority(pid: int | None) -> None:
    if not (WINDOWS and _background and pid):
        return
    handle = ctypes.windll.kernel32.OpenProcess(0x0200, False, pid)  # PROCESS_SET_INFORMATION
    if handle:
        ctypes.windll.kernel32.SetPriorityClass(handle, BELOW_NORMAL)
        ctypes.windll.kernel32.CloseHandle(handle)


def foreground_state() -> int:
    if not WINDOWS:
        return 0
    state = ctypes.c_int(0)
    try:
        if ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(state)) != 0:
            return 0
    except OSError:
        return 0
    return state.value


def running_programs() -> set[str]:
    if not WINDOWS:
        return set()
    proc = subprocess.run(
        ["tasklist", "/fo", "csv", "/nh"], capture_output=True, text=True, errors="replace", creationflags=NO_WINDOW
    )
    return {line.split('","')[0].strip('"').lower() for line in proc.stdout.splitlines() if line.startswith('"')}


def busy_app() -> str:
    """Arka plan modunda üretimi durduran uygulama; yoksa boş."""
    global _apps_cache
    if not _background:
        return ""
    if foreground_state() in FULLSCREEN_STATES:
        return "tam ekran oyun"
    if not _heavy_apps:
        return ""
    checked, found = _apps_cache
    if clock() - checked >= APP_CHECK_SECONDS:
        names = running_programs() & _heavy_apps
        found = sorted(names)[0] if names else ""
        _apps_cache = (clock(), found)
    return found


def interrupt() -> bool:
    """Çalışan parçayı kesmeli mi. Yalnızca oyun/ağır uygulama keser; mola ve kapanma parçayı bitirir."""
    return bool(busy_app())


def _stop_time(settings: dict[str, str]) -> tuple[int, int] | None:
    raw = settings.get("stop_at_time", "").strip()
    try:
        hour, minute = (int(p) for p in raw.split(":"))
    except ValueError:
        return None
    return (hour, minute) if 0 <= hour < 24 and 0 <= minute < 60 else None


def _crossed(settings: dict[str, str]) -> bool:
    """Bu kontrolle bir öncekinin arasında kapanma saati geçtiyse True. Uygulama o saatten sonra açılırsa tetiklenmez."""
    global _last_check
    current = local_now()
    previous, _last_check = _last_check, current
    target = _stop_time(settings)
    if not target or previous is None:
        return False
    moment = current.replace(hour=target[0], minute=target[1], second=0, microsecond=0)
    if moment > current:
        moment -= timedelta(days=1)
    return previous < moment <= current


def schedule_shutdown(reason: str) -> None:
    global _shutdown_at, _shutdown_reason
    if _shutdown_at:
        return
    log.warning("Bilgisayar %s sn sonra kapanacak: %s", SHUTDOWN_DELAY, reason)
    _run(["shutdown", "/s", "/t", str(SHUTDOWN_DELAY), "/c", f"Video Studio: {reason}"])
    _shutdown_at, _shutdown_reason = clock() + SHUTDOWN_DELAY, reason


def cancel_shutdown() -> None:
    global _shutdown_at, _shutdown_reason, _stopping, _worked, _reason
    if _shutdown_at:
        _run(["shutdown", "/a"])
    _shutdown_at, _shutdown_reason, _stopping, _worked = 0.0, "", False, False
    if _reason == "kapanis":
        _reason = ""


def hold(settings: dict[str, str], has_work: bool) -> str:
    """İşçinin yeni adım başlatmaması için sebep. Boşsa çalışabilir."""
    global _stopping, _reason
    configure(settings)
    if _crossed(settings) and (has_work or _worked):
        _stopping = True
        schedule_shutdown(f"saat {settings['stop_at_time']} oldu, üretim durduruldu")
    if _stopping:
        _reason = "kapanis"
    elif busy_app():
        _reason = "oyun"
    elif clock() < _break_until:
        _reason = "isi"
    else:
        _reason = ""
    return _reason


def gpu_released(value: bool | None = None) -> bool:
    """Oyun yüzünden ekran kartı bir kere boşaltılsın diye tutulan bayrak."""
    global _released
    if value is not None:
        _released = value
    return _released


def mark_worked() -> None:
    global _worked
    _worked = True


def clip_done(kind: str) -> None:
    """Ekran kartıyla üretilen her video klipten sonra sayar; sınırda soğuma molası başlar."""
    global _clips, _break_until
    if kind != "video" or not _break_every or not _break_minutes:
        return
    _clips += 1
    if _clips >= _break_every:
        _clips = 0
        _break_until = clock() + _break_minutes * 60
        log.info("Isı molası: %s dk", _break_minutes)


def end_break() -> None:
    global _break_until, _clips, _reason
    _break_until, _clips = 0.0, 0
    if _reason == "isi":
        _reason = ""


def queue_finished(settings: dict[str, str]) -> None:
    """Kuyruk boşaldığında çağrılır. Bu oturumda iş yapıldıysa ve ayar açıksa kapanır."""
    global _worked
    if settings.get("shutdown_when_done") == "true" and _worked and not _shutdown_at:
        schedule_shutdown("kuyruk bitti")
        _worked = False


def keep_awake(active: bool) -> None:
    """Hep aynı iş parçacığından (olay döngüsü) çağrılır; Windows bu ayarı iş parçacığına bağlar."""
    global _awake
    if not WINDOWS or active == _awake:
        return
    flags = ES_CONTINUOUS | ES_SYSTEM_REQUIRED if active else ES_CONTINUOUS
    ctypes.windll.kernel32.SetThreadExecutionState(flags)
    _awake = active


class _PowerStatus(ctypes.Structure):
    _fields_ = [
        ("ac", ctypes.c_ubyte),
        ("flag", ctypes.c_ubyte),
        ("percent", ctypes.c_ubyte),
        ("saver", ctypes.c_ubyte),
        ("life", ctypes.c_ulong),
        ("full", ctypes.c_ulong),
    ]


def battery() -> dict:
    """on_battery: şarj kablosu takılı değil. Pili olmayan bilgisayarda hep False."""
    if not WINDOWS:
        return {"on_battery": False, "percent": None}
    status = _PowerStatus()
    if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(status)):
        return {"on_battery": False, "percent": None}
    has_battery = status.flag != 128 and status.flag != 255
    percent = status.percent if status.percent <= 100 else None
    return {"on_battery": has_battery and status.ac == 0, "percent": percent}


HOLD_TEXT = {
    "kapanis": "Kapanma saati geldi. Üretim durdu, bilgisayar kapanıyor.",
    "oyun": "Arka plan modu: {app} açık, üretim bekliyor. Kapanınca kaldığı yerden devam eder.",
    "isi": "Isı molası: ekran kartı soğuyor, {minutes} dk sonra devam.",
}


def status() -> dict:
    reason, text = _reason, ""
    if reason:
        left = max(0, round((_break_until - clock()) / 60 + 0.49))
        text = HOLD_TEXT[reason].format(app=busy_app() or "ağır uygulama", minutes=left)
    return {
        "hold": reason,
        "hold_text": text,
        "break_left_sec": max(0, round(_break_until - clock())),
        "shutdown_pending": bool(_shutdown_at),
        "shutdown_left_sec": max(0, round(_shutdown_at - clock())) if _shutdown_at else 0,
        "shutdown_reason": _shutdown_reason,
        "background": _background,
        "sleep_blocked": _awake,
        **battery(),
    }
