"""tools/split_proxy.py against a local echo server; no network."""

import importlib.util
import socket
import threading

import pytest
from studio.settings import REPO_ROOT

spec = importlib.util.spec_from_file_location("split_proxy", REPO_ROOT / "tools" / "split_proxy.py")
proxy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(proxy)


def test_split_point_falls_inside_the_server_name():
    hello = b"\x16\x03\x01..." + b"gelbooru.com" + b"..."
    cut = proxy.split_point(hello, "gelbooru.com")
    assert hello[:cut].endswith(b"gelboo") and hello[cut:].startswith(b"ru.com")
    assert proxy.split_point(b"no name here", "gelbooru.com") == 1


@pytest.fixture
def echo():
    """An upstream that records each recv() and echoes everything back."""
    srv = socket.create_server(("127.0.0.1", 0))
    chunks = []

    def serve():
        conn, _ = srv.accept()
        with conn:
            while data := conn.recv(65536):
                chunks.append(data)
                conn.sendall(data)

    threading.Thread(target=serve, daemon=True).start()
    yield srv.getsockname()[1], chunks
    srv.close()


def connect(proxy_port: int, target: str) -> tuple[socket.socket, bytes]:
    c = socket.create_connection(("127.0.0.1", proxy_port), timeout=5)
    c.sendall(f"CONNECT {target} HTTP/1.1\r\nHost: {target}\r\n\r\n".encode())
    reply = b""
    while b"\r\n\r\n" not in reply and (chunk := c.recv(1024)):
        reply += chunk
    return c, reply


def test_relays_both_ways_and_cuts_the_first_write(echo):
    port, chunks = echo
    listener, proxy_port = proxy.start(allow=["127.0.0.1"])
    try:
        c, reply = connect(proxy_port, f"127.0.0.1:{port}")
        assert reply.startswith(b"HTTP/1.1 200")
        hello = b"\x16\x03\x01 server name 127.0.0.1 and the rest"
        c.sendall(hello)
        got = b""
        while len(got) < len(hello):
            got += c.recv(65536)
        c.close()
        assert got == hello  # nothing altered
        assert chunks[0] == hello[: proxy.split_point(hello, "127.0.0.1")]  # sent as two writes
    finally:
        listener.close()


def test_other_hosts_and_methods_are_refused():
    listener, proxy_port = proxy.start(allow=["gelbooru.com"])
    try:
        for target in ("example.com:443", "127.0.0.1:22"):
            c, reply = connect(proxy_port, target)
            c.close()
            assert reply.startswith(b"HTTP/1.1 403"), target
        c = socket.create_connection(("127.0.0.1", proxy_port), timeout=5)
        c.sendall(b"GET http://gelbooru.com/ HTTP/1.1\r\n\r\n")
        assert c.recv(1024).startswith(b"HTTP/1.1 403")
        c.close()
    finally:
        listener.close()
