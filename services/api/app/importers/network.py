"""HTTPS-only allowlist client with DNS pinned at connect time, rechecked at each redirect.
It bypasses environment proxies deliberately: a proxy must not re-resolve an untrusted host.
"""

import http.client
import ipaddress
import socket
import ssl
import time
from urllib.parse import urlsplit, urljoin, urlunsplit
from app.errors import AppError


def validate_url(url, hosts, resolver=socket.getaddrinfo):
    try:
        parsed = urlsplit(url)
        if (
            parsed.scheme != "https"
            or parsed.username
            or parsed.password
            or parsed.fragment
            or parsed.port not in (None, 443)
        ):
            raise ValueError()
        host = (parsed.hostname or "").encode("idna").decode("ascii").lower().rstrip(".")
        if not host or host not in {h.lower().rstrip(".") for h in hosts}:
            raise ValueError()
        addresses = {entry[4][0] for entry in resolver(host, 443, type=socket.SOCK_STREAM)}
        if not addresses or any(not ipaddress.ip_address(ip).is_global for ip in addresses):
            raise ValueError()
        return parsed, host, sorted(addresses)[0]
    except (ValueError, OSError, UnicodeError):
        raise AppError("SOURCE_RESTRICTED", "来源不在允许列表或指向不允许访问的网络地址", 422) from None


class PinnedHTTPS(http.client.HTTPSConnection):
    def __init__(self, host, ip, timeout=20):
        super().__init__(host, 443, timeout=timeout, context=ssl.create_default_context())
        self.pinned_ip = ip

    def connect(self):
        sock = socket.create_connection((self.pinned_ip, 443), self.timeout)
        self.sock = self._context.wrap_socket(sock, server_hostname=self.host)


class SafeFetcher:
    def __init__(self, hosts, timeout=120):
        self.hosts, self.timeout = hosts, timeout

    def open(self, url, method="GET", headers=None):
        for _ in range(5):
            parsed, host, ip = validate_url(url, self.hosts)
            connection = PinnedHTTPS(host, ip, min(20, self.timeout))
            try:
                path = urlunsplit(("", "", parsed.path or "/", parsed.query, ""))
                connection.request(
                    method,
                    path,
                    headers={
                        "User-Agent": "Reel2Script/1.0 metadata-and-authorized-import",
                        "Accept-Encoding": "identity",
                        **(headers or {}),
                    },
                )
                response = connection.getresponse()
            except Exception:
                connection.close()
                raise AppError("IMPORT_TIMEOUT", "来源连接失败或超时", 504, True) from None
            if response.status in (301, 302, 303, 307, 308):
                location = response.getheader("Location")
                response.close()
                connection.close()
                if not location:
                    raise AppError("SOURCE_UNSUPPORTED", "来源重定向无效", 422)
                url = urljoin(url, location)
                continue
            if response.status in (401, 403):
                response.close()
                connection.close()
                raise AppError("SOURCE_LOGIN_REQUIRED", "来源需要权限，请上传授权源文件", 422)
            if response.status >= 400:
                response.close()
                connection.close()
                raise AppError("SOURCE_UNSUPPORTED", "来源当前不可获取，请上传授权源文件", 422)
            return connection, response, url
        raise AppError("SOURCE_RESTRICTED", "来源重定向过多", 422)

    def read(self, url, max_bytes=1024 * 1024):
        connection, response, _ = self.open(url)
        try:
            if int(response.getheader("Content-Length", "0")) > max_bytes:
                raise AppError("MEDIA_TOO_LARGE", "来源响应超过限额", 413)
            data = response.read(max_bytes + 1)
            if len(data) > max_bytes:
                raise AppError("MEDIA_TOO_LARGE", "来源响应超过限额", 413)
            return data
        finally:
            response.close()
            connection.close()

    def download(self, url, path, max_bytes, checkpoint=lambda: None):
        connection, response, _ = self.open(url)
        total = 0
        started = time.monotonic()
        expected = int(response.getheader("Content-Length", "0"))
        try:
            if expected > max_bytes:
                raise AppError("MEDIA_TOO_LARGE", "来源媒体超过限额", 413)
            mime = response.getheader("Content-Type", "").split(";")[0]
            if mime not in (
                "video/mp4",
                "video/quicktime",
                "video/x-matroska",
                "video/webm",
                "application/octet-stream",
            ):
                raise AppError("INVALID_MEDIA", "来源不是直接媒体文件；请上传授权视频", 422)
            with path.open("wb") as output:
                while data := response.read(256 * 1024):
                    checkpoint()
                    total += len(data)
                    if total > max_bytes:
                        raise AppError("MEDIA_TOO_LARGE", "来源媒体超过限额", 413)
                    if time.monotonic() - started > self.timeout:
                        raise AppError("IMPORT_TIMEOUT", "下载超过总时限", 504, True)
                    output.write(data)
                    # Bound a single download to ~8MiB/s without busy polling.
                    ahead = total / (8 * 1024 * 1024) - (time.monotonic() - started)
                    if ahead > 0:
                        time.sleep(min(ahead, 0.1))
            if expected and total != expected:
                raise AppError("INVALID_MEDIA", "来源传输中断，体积不完整", 422)
            return total, mime
        finally:
            response.close()
            connection.close()
