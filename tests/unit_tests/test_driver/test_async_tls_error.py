import socket
import ssl
import threading

import pytest

import clickhouse_connect
from clickhouse_connect.driver.exceptions import OperationalError


def _plain_http_server():
    srv = socket.create_server(("127.0.0.1", 0))
    port = srv.getsockname()[1]

    def handle(conn):
        try:
            conn.recv(1024)
            conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nOK")
        except OSError:
            pass
        finally:
            conn.close()

    def accept_loop():
        while True:
            try:
                conn, _ = srv.accept()
            except OSError:
                break
            threading.Thread(target=handle, args=(conn,), daemon=True).start()

    thread = threading.Thread(target=accept_loop, daemon=True)
    thread.start()
    return srv, port


def _closed_port():
    sock = socket.create_server(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def _root_cause(exc: BaseException) -> BaseException:
    root = exc
    while root.__cause__ or root.__context__:
        root = root.__cause__ or root.__context__
    return root


@pytest.mark.asyncio
async def test_async_tls_error_preferred_over_later_connect_error(monkeypatch):
    srv, tls_port = _plain_http_server()
    refused_port = _closed_port()
    real_getaddrinfo = socket.getaddrinfo

    def fake_getaddrinfo(host, port, *args, **kwargs):
        if host == "two-a.test":
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", p)) for p in (tls_port, refused_port)]
        return real_getaddrinfo(host, port, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)
    try:
        with pytest.raises(OperationalError) as exc_info:
            client = await clickhouse_connect.get_async_client(
                host="two-a.test",
                port=tls_port,
                interface="https",
                verify=False,
            )
            try:
                await client.ping()
            finally:
                await client.close()
        assert isinstance(_root_cause(exc_info.value), ssl.SSLError)
    finally:
        srv.close()
