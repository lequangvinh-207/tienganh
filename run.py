import socket
import threading
import time
import webbrowser

import uvicorn

HOST = "127.0.0.1"
PORT = 8000


def find_available_port(host: str, preferred_port: int, attempts: int = 20) -> int:
    for port in range(preferred_port, min(preferred_port + attempts, 65536)):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            try:
                sock.bind((host, port))
            except OSError:
                continue
        return port

    raise SystemExit(
        f"Không tìm thấy cổng trống từ {preferred_port} đến "
        f"{min(preferred_port + attempts - 1, 65535)}."
    )


def open_browser(url: str):
    time.sleep(1.2)
    webbrowser.open(url)

if __name__ == "__main__":
    port = find_available_port(HOST, PORT)
    url = f"http://{HOST}:{port}"
    print("=" * 60)
    print("  ART DECO ENGLISH VOCABULARY VAULT (100% OFFLINE)")
    if port != PORT:
        print(f"  Port {PORT} is busy; using port {port} instead.")
    print(f"  Server is starting at {url}")
    print("=" * 60)
    threading.Thread(target=open_browser, args=(url,), daemon=True).start()
    uvicorn.run("main:app", host=HOST, port=port, reload=False)
