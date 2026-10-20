import base64
import hashlib
import json
from html.parser import HTMLParser
from urllib.parse import urlsplit, urlunsplit
from cryptography.fernet import Fernet, InvalidToken
from app.config import Settings
from app.errors import AppError
from app.importers.network import SafeFetcher, validate_url


def encrypted_ref(config):
    secret = config.session_secret.get_secret_value()
    if len(secret) < 32:
        raise AppError("SECRET_UNCONFIGURED", "请配置至少 32 字符 SESSION_SECRET", 503)
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(secret.encode()).digest()))


def seal(url, owner, config):
    return encrypted_ref(config).encrypt(json.dumps({"url": url, "owner": owner}).encode()).decode()


def unseal(token, owner, config):
    try:
        data = json.loads(encrypted_ref(config).decrypt(token.encode(), ttl=3600))
        if data["owner"] != owner:
            raise ValueError()
        return data["url"]
    except (InvalidToken, ValueError, KeyError):
        raise AppError("SOURCE_RESTRICTED", "来源预览已过期或不属于当前账户，请重新预览", 422) from None


def masked_url(url):
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, "[redacted]" if parts.query else "", ""))


class MetadataParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.title = ""
        self.in_title = False

    def handle_starttag(self, tag, attrs):
        data = dict(attrs)
        if tag == "title":
            self.in_title = True
        if tag == "meta" and data.get("property") == "og:title":
            self.title = data.get("content", "")[:200]

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False

    def handle_data(self, data):
        if self.in_title and not self.title:
            self.title = data.strip()[:200]


class DirectMediaResolver:
    version = "1.0"

    def __init__(self, config):
        self.config = config
        self.hosts = [h.strip() for h in config.direct_media_hosts.split(",") if h.strip()]

    def supports(self, url):
        return urlsplit(url).hostname in self.hosts

    def resolve(self, url, owner):
        validate_url(url, self.hosts)
        fetcher = SafeFetcher(self.hosts)
        try:
            connection, response, _ = fetcher.open(url, "HEAD")
        except AppError as error:
            if error.code != "SOURCE_LOGIN_REQUIRED":
                raise
            # SigV4 GET signatures cannot authorize HEAD. Read response metadata only using a one-byte range.
            # A genuine access denial still fails; no cookies or permission bypass are introduced.
            connection, response, _ = fetcher.open(url, "GET", headers={"Range": "bytes=0-0"})
        try:
            mime = response.getheader("Content-Type", "").split(";")[0]
            importable = mime in ("video/mp4", "video/quicktime", "video/x-matroska", "video/webm")
            return {
                "provider": "direct_media",
                "normalized_url": masked_url(url),
                "status": "resolved" if importable else "requires_authorized_file",
                "title": urlsplit(url).path.rsplit("/", 1)[-1][:200],
                "cover_url": None,
                "episodes": [
                    {
                        "episode_number": None,
                        "title": None,
                        "importable": importable,
                        "source_ref": seal(url, owner, self.config) if importable else None,
                    }
                ],
                "reason_code": None if importable else "SOURCE_UNSUPPORTED",
            }
        finally:
            response.close()
            connection.close()


class HongguoMetadataResolver:
    version = "1.0-metadata-only"

    def __init__(self, config):
        self.hosts = [h.strip() for h in config.metadata_hosts.split(",") if h.strip()]

    def supports(self, url):
        return urlsplit(url).hostname in ("hongguoduanju.com", "www.hongguoduanju.com")

    def resolve(self, url, owner):
        parser = MetadataParser()
        parser.feed(SafeFetcher(self.hosts).read(url).decode("utf-8", errors="replace"))
        return {
            "provider": "hongguo_metadata",
            "normalized_url": masked_url(url),
            "status": "metadata_only",
            "title": parser.title or None,
            "cover_url": None,
            "episodes": [],
            "reason_code": "requires_authorized_file",
        }


class GenericMetadataOnlyResolver(HongguoMetadataResolver):
    def supports(self, url):
        return urlsplit(url).hostname in self.hosts

    def resolve(self, url, owner):
        data = super().resolve(url, owner)
        data["provider"] = "generic_metadata_only"
        return data


class YtDlpResolver:
    """Intentionally blocked until a sandboxed site adapter passes the SSRF/authorization acceptance.
    General-purpose yt-dlp would resolve extra unvalidated hosts; never silently invoke it here.
    """

    def supports(self, url):
        return False

    def resolve(self, url, owner):
        raise AppError("SOURCE_UNSUPPORTED", "该站点尚未完成安全适配，请上传授权源文件", 422)


def resolve(url, owner, config: Settings):
    for resolver in [
        HongguoMetadataResolver(config),
        DirectMediaResolver(config),
        GenericMetadataOnlyResolver(config),
    ]:
        if resolver.supports(url):
            return resolver.resolve(url, owner)
    raise AppError("SOURCE_UNSUPPORTED", "来源尚未支持；请上传有权处理的源视频文件", 422)
