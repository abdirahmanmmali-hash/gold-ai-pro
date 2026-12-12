"""Starts everything as ONE program: website + data collector + signals + alerts.
   python -m app.main"""
import os, socket, subprocess, threading, time, webbrowser
from app import config, migrate, worker, server

def phone_addresses(port):
    out = []
    try:
        ip = subprocess.run(["tailscale", "ip", "-4"], capture_output=True, text=True, timeout=5).stdout.split()
        if ip: out.append(f"http://{ip[0]}:{port}   (Tailscale: works anywhere)")
    except Exception:
        pass
    try:
        sk = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); sk.connect(("8.8.8.8", 80))
        out.append(f"http://{sk.getsockname()[0]}:{port}   (home Wi-Fi only)"); sk.close()
    except Exception:
        pass
    return out

def main():
    migrate.main()
    srv, port = server.start(config.DASH_PORT)
    url = f"http://127.0.0.1:{port}"
    threading.Thread(target=worker.main, daemon=True, name="worker").start()
    print(f"\n  Website is running at {url}")
    if not server.is_local(config.DASH_HOST):
        print("  On your iPhone, open Safari and go to one of:")
        for a in phone_addresses(port): print("    " + a)
        print(f"  Login: user '{config.DASH_USER}' + your DASH_PASSWORD")
    print("  Keep this window open. Press Ctrl+C to stop.\n")
    if not os.getenv("HEADLESS"):
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("Stopped.")

if __name__ == "__main__":
    main()
