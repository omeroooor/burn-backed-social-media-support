"""Two-host experiment building blocks using real files and content hashes."""

from hashlib import sha256
from pathlib import Path


class HostUnavailable(OSError):
    pass


class ContentHost:
    def __init__(self, root: Path):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.online = True

    def _path(self, content_hash: str) -> Path:
        if (len(content_hash) != 64 or
                any(character not in "0123456789abcdef" for character in content_hash)):
            raise ValueError("invalid SHA-256 content hash")
        return self.root / content_hash

    def put(self, content: bytes) -> str:
        if not self.online:
            raise HostUnavailable("host is offline")
        content_hash = sha256(content).hexdigest()
        self._path(content_hash).write_bytes(content)
        return content_hash

    def get(self, content_hash: str) -> bytes:
        if not self.online:
            raise HostUnavailable("host is offline")
        content = self._path(content_hash).read_bytes()
        if sha256(content).hexdigest() != content_hash:
            raise ValueError("content integrity check failed")
        return content


def copy_content(source: ContentHost, destination: ContentHost, content_hash: str) -> str:
    """Off-chain data copy; never modifies a protocol's reward destination."""
    return destination.put(source.get(content_hash))
