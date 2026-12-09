import platform
import subprocess
import time
import webbrowser


def shutdown_computer(delay_seconds: int = 10) -> None:
    system = platform.system()
    print(f"\nShutting down in {delay_seconds} seconds... Press Ctrl+C to cancel.")
    time.sleep(delay_seconds)

    if system == "Windows":
        subprocess.run(["shutdown", "/s", "/t", "0"], check=True)
    elif system == "Darwin":  # macOS
        subprocess.run(["sudo", "shutdown", "-h", "now"], check=True)
    elif system == "Linux":
        subprocess.run(["shutdown", "-h", "now"], check=True)
    else:
        raise OSError(f"Unsupported operating system: {system}")


def main() -> None:
    url = input("Paste YouTube URL: ").strip()
    if not url.startswith(("http://", "https://")):
        url = "https://" + url

    watch_seconds = int(input("How many seconds should it stay open? "))

    print(f"Opening {url}...")
    webbrowser.open(url)

    try:
        time.sleep(watch_seconds)
        shutdown_computer(delay_seconds=10)
    except KeyboardInterrupt:
        print("\nCancelled. Shutdown aborted.")


if __name__ == "__main__":
    main()