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


def cli_main():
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


def main():
    import tkinter as tk
    from tkinter import ttk, messagebox
    import queue

    root = tk.Tk()
    root.title("Local HTTP Test Monitor")
    root.geometry("620x430")
    events = queue.Queue()
    stop = threading.Event()
    worker = None
    closing = False
    counts = [0, 0]
    ttk.Label(root, text="Local HTTP smoke tests (loopback only)").pack(pady=8)
    urls = ttk.Entry(root, width=65)
    urls.insert(0, "http://127.0.0.1:8000/")
    urls.pack(padx=12, fill="x")
    ttk.Label(root, text="Repeats (1–100)").pack()
    repeats = ttk.Entry(root)
    repeats.insert(0, "1")
    repeats.pack()
    summary = ttk.Label(root, text="Ready")
    summary.pack(pady=8)
    output = tk.Text(root, height=10, state="disabled")
    output.pack(fill="both", expand=True, padx=12)
    buttons = ttk.Frame(root)
    buttons.pack(pady=8)

    def start():
        nonlocal worker
        if worker is not None:
            return
        try:
            items = urls.get().split()
            n = int(repeats.get())
            if not items or len(items) > 10 or not 1 <= n <= 100:
                raise ValueError("Enter 1–10 local URLs and 1–100 repeats.")
            for item in items:
                target(item)
        except ValueError as exc:
            messagebox.showerror("Invalid input", str(exc))
            return
        counts[:] = [0, 0]
        output.configure(state="normal")
        output.delete("1.0", "end")
        output.configure(state="disabled")
        stop.clear()
        start_button.configure(state="disabled")
        summary.configure(text="Running")

        def work():
            try:
                run(items, n, stop, lambda *args: events.put(args))
            except Exception as exc:
                events.put((False, "Test error", str(exc)))

        worker = threading.Thread(target=work, daemon=False)
        worker.start()

    def poll():
        nonlocal worker
        while True:
            try:
                ok, url, msg = events.get_nowait()
            except queue.Empty:
                break
            counts[0 if ok else 1] += 1
            output.configure(state="normal")
            output.insert("end", f"{url}: {msg}\n")
            if int(output.index("end-1c").split(".")[0]) > 201:
                output.delete("1.0", "2.0")
            output.see("end")
            output.configure(state="disabled")
        if worker is not None and not worker.is_alive() and events.empty():
            worker.join()
            worker = None
            start_button.configure(state="normal")
        total = sum(counts)
        rate = counts[0] / total * 100 if total else 0
        summary.configure(text=f"{'Running' if worker else 'Idle'} | Passed {counts[0]} | Failed {counts[1]} | {rate:.1f}%")
        if closing and worker is None:
            root.destroy()
        else:
            root.after(100, poll)

    def close():
        nonlocal closing
        closing = True
        stop.set()
        start_button.configure(state="disabled")

    start_button = ttk.Button(buttons, text="Start", command=start)
    start_button.pack(side="left", padx=5)
    ttk.Button(buttons, text="Stop", command=stop.set).pack(side="left", padx=5)
    root.protocol("WM_DELETE_WINDOW", close)
    root.after(100, poll)
    root.mainloop()


if __name__ == "__main__":
    main()
