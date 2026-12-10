import base64
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
import json
import os
import shutil
import socket
import struct
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

BROWSER_CANDIDATES = [
    r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe",
    r"C:\Program Files (x86)\BraveSoftware\Brave-Browser\Application\brave.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\BraveSoftware\Brave-Browser\Application\brave.exe"),
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
]

_PORT_LOCK = threading.Lock()
_USED_PORTS: set[int] = set()
_PRINT_LOCK = threading.Lock()


@dataclass(frozen=True)
class PingConfig:
    browser_path: str
    urls: list[str]
    worker_count: int
    repeat_count: int
    initial_seconds: int
    after_forward_seconds: int


def log(msg: str) -> None:
    with _PRINT_LOCK:
        print(msg, flush=True)


# --- Browser & Port Management Module ---


def find_browser() -> str | None:
    for path in BROWSER_CANDIDATES:
        if os.path.exists(path):
            return path
    for name in ("brave", "msedge", "chrome"):
        found = shutil.which(name)
        if found:
            return found
    return None


def allocate_free_port() -> int:
    with _PORT_LOCK:
        while True:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
                sock.bind(("127.0.0.1", 0))
                port = int(sock.getsockname()[1])
            if port not in _USED_PORTS:
                _USED_PORTS.add(port)
                return port


def release_port(port: int | None) -> None:
    if port is None:
        return
    with _PORT_LOCK:
        _USED_PORTS.discard(port)


def launch_minimized_browser(
    browser_path: str,
    profile_dir: str,
    port: int,
    initial_url: str,
) -> subprocess.Popen[bytes]:
    kwargs: dict[str, object] = {
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
    }
    if os.name == "nt":
        startupinfo = subprocess.STARTUPINFO()
        startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        startupinfo.wShowWindow = 7  # SW_SHOWMINNOACTIVE
        kwargs["startupinfo"] = startupinfo

    return subprocess.Popen(
        [
            browser_path,
            f"--user-data-dir={profile_dir}",
            f"--remote-debugging-port={port}",
            "--remote-allow-origins=*",
            "--headless=new",
            "--window-position=-32000,-32000",
            "--mute-audio",
            "--disable-extensions",
            "--no-first-run",
            "--no-default-browser-check",
            "--autoplay-policy=no-user-gesture-required",
            initial_url,
        ],
        **kwargs,
    )


def close_browser(proc: subprocess.Popen[bytes] | None, temp_dir: str | None) -> None:
    if proc is not None:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                pass
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        elif proc.poll() is None:
            proc.kill()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            pass

    if temp_dir and os.path.exists(temp_dir):
        for _ in range(5):
            try:
                shutil.rmtree(temp_dir)
                break
            except OSError:
                time.sleep(0.2)
        else:
            shutil.rmtree(temp_dir, ignore_errors=True)


# --- CDP Communication Submodule ---


def get_cdp_targets(port: int, timeout: float = 15.0) -> list[dict[str, object]]:
    deadline = time.monotonic() + timeout
    endpoint = f"http://127.0.0.1:{port}/json/list"
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(endpoint, timeout=1.0) as resp:
                targets = json.loads(resp.read().decode("utf-8"))
            if isinstance(targets, list) and targets:
                return targets
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError):
            pass
        time.sleep(0.25)
    return []


def get_page_target(port: int, timeout: float = 15.0) -> tuple[str | None, str | None]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        for target in get_cdp_targets(port, timeout=1.0):
            if target.get("type") == "page" and target.get("webSocketDebuggerUrl"):
                return str(target.get("id", "")), str(target["webSocketDebuggerUrl"])
        time.sleep(0.25)
    return None, None


def _recv_exact(sock: socket.socket, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("WebSocket closed")
        buf.extend(chunk)
    return bytes(buf)


def _recv_ws_json(sock: socket.socket) -> dict[str, object]:
    while True:
        b1, b2 = _recv_exact(sock, 2)
        opcode = b1 & 0x0F
        masked = (b2 & 0x80) != 0
        length = b2 & 0x7F
        if length == 126:
            (length,) = struct.unpack("!H", _recv_exact(sock, 2))
        elif length == 127:
            (length,) = struct.unpack("!Q", _recv_exact(sock, 8))

        mask_key = _recv_exact(sock, 4) if masked else b""
        payload = _recv_exact(sock, length)
        if masked:
            payload = bytes(b ^ mask_key[i % 4] for i, b in enumerate(payload))

        if opcode == 0x8:
            return {}
        if opcode == 0x9:
            continue
        if opcode == 0x1:
            return json.loads(payload.decode("utf-8"))


def send_cdp_command(
    ws_url: str,
    method: str,
    params: dict[str, object] | None = None,
) -> dict[str, object]:
    parsed = urllib.parse.urlparse(ws_url)
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port or 80
    path = parsed.path or "/"

    ws_key = base64.b64encode(os.urandom(16)).decode("ascii")
    handshake = (
        f"GET {path} HTTP/1.1\r\n"
        f"Host: {host}:{port}\r\n"
        f"Upgrade: websocket\r\n"
        f"Connection: Upgrade\r\n"
        f"Sec-WebSocket-Key: {ws_key}\r\n"
        f"Sec-WebSocket-Version: 13\r\n\r\n"
    ).encode("ascii")

    payload = json.dumps({"id": 1, "method": method, "params": params or {}}).encode("utf-8")
    mask = os.urandom(4)
    masked_payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))

    length = len(payload)
    if length < 126:
        header = struct.pack("!BB", 0x81, 0x80 | length)
    elif length < 65536:
        header = struct.pack("!BBH", 0x81, 0x80 | 126, length)
    else:
        header = struct.pack("!BBQ", 0x81, 0x80 | 127, length)

    try:
        with socket.create_connection((host, port), timeout=5.0) as sock:
            sock.sendall(handshake)
            buf = b""
            while b"\r\n\r\n" not in buf:
                chunk = sock.recv(1024)
                if not chunk:
                    return {}
                buf += chunk

            sock.sendall(header + mask + masked_payload)
            sock.settimeout(3.0)
            while True:
                msg = _recv_ws_json(sock)
                if not msg:
                    return {}
                if msg.get("id") == 1:
                    return msg
    except (OSError, TimeoutError, ConnectionError, json.JSONDecodeError):
        return {}


# --- Tab & Playback Submodule ---


def open_next_tab_http(port: int, url: str) -> tuple[str | None, str | None]:
    encoded_url = urllib.parse.quote(url, safe=":/?=&%#")
    endpoint = f"http://127.0.0.1:{port}/json/new?{encoded_url}"
    for method in ("PUT", "GET"):
        try:
            req = urllib.request.Request(endpoint, method=method)
            with urllib.request.urlopen(req, timeout=5.0) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            if isinstance(data, dict) and data.get("webSocketDebuggerUrl"):
                return str(data.get("id", "")), str(data["webSocketDebuggerUrl"])
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError):
            pass
    return None, None


def close_tab_http(port: int, target_id: str) -> None:
    endpoint = f"http://127.0.0.1:{port}/json/close/{target_id}"
    try:
        with urllib.request.urlopen(endpoint, timeout=3.0):
            pass
    except (urllib.error.URLError, TimeoutError, OSError):
        pass


def navigate_cdp(ws_url: str, url: str) -> None:
    send_cdp_command(ws_url, "Page.navigate", {"url": url})


def wait_until_video_playing_cdp(ws_url: str, timeout: float = 25.0) -> bool:
    js = (
        "(() => {"
        " if (document.readyState === 'loading') return false;"
        " const v = document.querySelector('video');"
        " if (!v) return false;"
        " if (v.paused) { v.muted = true; v.play().catch(() => {}); }"
        " return v.readyState >= 2 && !v.paused;"
        "})()"
    )
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        resp = send_cdp_command(
            ws_url,
            "Runtime.evaluate",
            {"expression": js, "returnByValue": True},
        )
        result = resp.get("result")
        if isinstance(result, dict):
            inner = result.get("result")
            if isinstance(inner, dict) and inner.get("value") is True:
                return True
        time.sleep(0.5)
    return False


def forward_10_seconds_cdp(ws_url: str) -> None:
    js = (
        "(() => {"
        " const v = document.querySelector('video');"
        " if (v) { v.currentTime += 10; return true; }"
        " return false;"
        "})()"
    )
    send_cdp_command(ws_url, "Runtime.evaluate", {"expression": js})


# --- Worker Execution Module ---


def run_worker(
    worker_id: int,
    config: PingConfig,
    stop_event: threading.Event,
) -> None:
    proc: subprocess.Popen[bytes] | None = None
    temp_dir: str | None = None
    port: int | None = None
    active_target_id: str | None = None
    ws_url: str | None = None

    try:
        for run_idx in range(1, config.repeat_count + 1):
            for url_idx, url in enumerate(config.urls, start=1):
                if stop_event.is_set():
                    return

                tag = (
                    f"[Worker {worker_id}/{config.worker_count}] "
                    f"[Run {run_idx}/{config.repeat_count}] "
                    f"[URL {url_idx}/{len(config.urls)}]"
                )
                log(f"{tag} Opening {url}...")

                if proc is None or proc.poll() is not None:
                    close_browser(proc, temp_dir)
                    release_port(port)
                    port = allocate_free_port()
                    temp_dir = tempfile.mkdtemp(prefix=f"ping_w{worker_id}_")
                    proc = launch_minimized_browser(config.browser_path, temp_dir, port, url)
                    active_target_id, ws_url = get_page_target(port)
                elif ws_url and port is not None:
                    prev_target_id = active_target_id
                    new_target_id, new_ws_url = open_next_tab_http(port, url)
                    if new_ws_url:
                        active_target_id = new_target_id
                        ws_url = new_ws_url
                        if prev_target_id:
                            close_tab_http(port, prev_target_id)
                    else:
                        navigate_cdp(ws_url, url)

                if ws_url:
                    log(f"{tag} Waiting for video to load and start playing...")
                    if not wait_until_video_playing_cdp(ws_url):
                        log(f"{tag} Video play check timed out; starting timer anyway.")
                else:
                    log(f"{tag} CDP not attached; waiting with fallback timer.")

                if stop_event.wait(config.initial_seconds):
                    return

                if ws_url:
                    log(f"{tag} Forwarding 10 seconds...")
                    forward_10_seconds_cdp(ws_url)

                if stop_event.wait(config.after_forward_seconds):
                    return
    finally:
        log(f"[Worker {worker_id}/{config.worker_count}] Closing window and deleting temp profile...")
        close_browser(proc, temp_dir)
        release_port(port)


# --- Input & Orchestration Module ---


def prompt_int(label: str, default: int) -> int:
    raw = input(f"{label} [default {default}]: ").strip()
    return int(raw) if raw else default


def collect_config() -> PingConfig:
    browser_path = find_browser()
    if not browser_path:
        raise FileNotFoundError("Edge or Chrome executable not found.")

    url_count = prompt_int("How many URLs do you want to ping?", 1)
    urls: list[str] = []
    for i in range(url_count):
        url = input(f"Paste YouTube URL #{i + 1}: ").strip()
        if not url.startswith(("http://", "https://")):
            url = "https://" + url
        urls.append(url)

    worker_count = prompt_int("How many concurrent workers (windows) should run?", 1)
    repeat_count = prompt_int("How many times should each worker run the URLs?", 1)
    initial_seconds = prompt_int("Seconds to play before forwarding 10s", 5)
    after_forward_seconds = prompt_int("Seconds to run after forwarding", 5)

    return PingConfig(
        browser_path=browser_path,
        urls=urls,
        worker_count=max(1, worker_count),
        repeat_count=max(1, repeat_count),
        initial_seconds=max(0, initial_seconds),
        after_forward_seconds=max(0, after_forward_seconds),
    )


def main() -> None:
    config = collect_config()
    stop_event = threading.Event()

    try:
        with ThreadPoolExecutor(max_workers=config.worker_count) as executor:
            futures = [
                executor.submit(run_worker, worker_id, config, stop_event)
                for worker_id in range(1, config.worker_count + 1)
            ]
            for future in as_completed(futures):
                try:
                    future.result()
                except Exception as exc:
                    log(f"Worker error: {exc}")
        print("Done. Stopped running.")
    except KeyboardInterrupt:
        print("\nTerminated. Stopping all workers and cleaning up...")
    finally:
        stop_event.set()


if __name__ == "__main__":
    main()
