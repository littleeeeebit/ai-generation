"""A local HTTP CONNECT proxy that sends the TLS ClientHello in two TCP segments, cut inside the
server name, for networks that reset a TLS handshake by the name it carries (SNI filtering).

    python tools/split_proxy.py [--port 8881] [--allow gelbooru.com ...]
    HTTPS_PROXY=http://127.0.0.1:8881 python tools/fetch_gelbooru_tags.py

`tools/fetch_gelbooru_tags.py --split-hello` starts it in-process instead. It listens on
127.0.0.1 only and connects only to the hosts it is allowed; everything else gets 403. TLS is
not touched: the bytes are relayed as they are, only the first client write is cut in two.
Measured 2026-09-25: gelbooru.com resets the plain handshake from this network and answers
through this proxy.
"""

import argparse
import socket
import threading
import time

DEFAULT_ALLOW = ("gelbooru.com",)
GAP = 0.05  # seconds between the two halves, so they leave as separate segments


def split_point(hello: bytes, host: str) -> int:
    """Where to cut the ClientHello: the middle of the server name, else after the first byte."""
    i = hello.find(host.encode())
    return i + len(host) // 2 if i > 0 else 1


def _pipe(src: socket.socket, dst: socket.socket) -> None:
    try:
        while data := src.recv(65536):
            dst.sendall(data)
    except OSError:
        pass
    finally:
        for s in (src, dst):
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


def _handle(client: socket.socket, allow: set[str]) -> None:
    try:
        head = b""
        while b"\r\n\r\n" not in head:
            chunk = client.recv(4096)
            if not chunk or len(head) > 16384:
                return
            head += chunk
        method, target, _ = head.split(b"\r\n", 1)[0].decode("latin-1").split(" ", 2)
        host, _, port = target.rpartition(":")
        if method != "CONNECT" or host not in allow or not port.isdigit():
            client.sendall(b"HTTP/1.1 403 Forbidden\r\n\r\n")
            return
        try:
            server = socket.create_connection((host, int(port)), timeout=15)
        except OSError:
            client.sendall(b"HTTP/1.1 502 Bad Gateway\r\n\r\n")
            return
        server.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        client.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
        hello = client.recv(65536)
        cut = split_point(hello, host)
        server.sendall(hello[:cut])
        time.sleep(GAP)
        server.sendall(hello[cut:])
        server.settimeout(None)
        threading.Thread(target=_pipe, args=(server, client), daemon=True).start()
        _pipe(client, server)
    except (OSError, ValueError):
        pass
    finally:
        client.close()


def start(port: int = 0, allow=DEFAULT_ALLOW) -> tuple[socket.socket, int]:
    """Listen on 127.0.0.1 in a daemon thread. -> (listener, port); close the listener to stop."""
    listener = socket.create_server(("127.0.0.1", port))
    allowed = set(allow)

    def accept():
        while True:
            try:
                conn, _ = listener.accept()
            except OSError:  # closed
                return
            threading.Thread(target=_handle, args=(conn, allowed), daemon=True).start()

    threading.Thread(target=accept, daemon=True).start()
    return listener, listener.getsockname()[1]


def main() -> None:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--port", type=int, default=8881)
    ap.add_argument("--allow", nargs="+", default=list(DEFAULT_ALLOW), help="hosts it may reach")
    args = ap.parse_args()
    listener, port = start(args.port, args.allow)
    print(f"split proxy on http://127.0.0.1:{port} for {', '.join(args.allow)}; Ctrl+C stops it")
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        listener.close()


if __name__ == "__main__":
    main()
