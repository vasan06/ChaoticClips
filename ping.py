"""Local-only HTTP smoke testing. No external playback or persistent state."""
import http.client
import ipaddress
import threading
from urllib.parse import urlsplit


def target(url):
    parsed = urlsplit(url)
    if parsed.scheme != "http" or parsed.username or parsed.password or parsed.fragment:
        raise ValueError("Use an HTTP URL on a loopback IP address.")
    try:
        address = ipaddress.ip_address(parsed.hostname or "")
    except ValueError:
        raise ValueError("Use a numeric loopback IP, such as 127.0.0.1.") from None
    if not address.is_loopback:
        raise ValueError("Only loopback test targets are supported.")
    path = parsed.path or "/"
    if parsed.query:
        path += "?" + parsed.query
    return str(address), parsed.port or 80, path


def check(url):
    host, port, path = target(url)
    conn = http.client.HTTPConnection(host, port, timeout=2)
    try:
        conn.request("GET", path)
        response = conn.getresponse()
        return 200 <= response.status < 300, f"HTTP {response.status}"
    except (OSError, http.client.HTTPException) as exc:
        return False, str(exc)
    finally:
        conn.close()


def run(urls, repeats, stop, report):
    for _ in range(repeats):
        for url in urls:
            if stop.is_set():
                return
            ok, message = check(url)
            report(ok, url, message)
            if stop.wait(0.2):
                return


def main():
    urls = input("Local HTTP URLs (space separated): ").split()
    for url in urls:
        target(url)
    repeats = int(input("Repeats (1-100): "))
    if not urls or not 1 <= repeats <= 100:
        raise ValueError("Enter URLs and a repeat count from 1 to 100.")
    stop = threading.Event()
    try:
        run(urls, repeats, stop, lambda ok, url, msg: print(url, ok, msg))
    except KeyboardInterrupt:
        stop.set()


if __name__ == "__main__":
    main()
