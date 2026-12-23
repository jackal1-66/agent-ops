"""The list of source documents (sources.yaml) and their download."""

import hashlib
import json
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from importlib import resources
from pathlib import Path
from typing import Literal

import httpx
import yaml
from pydantic import BaseModel, ConfigDict, TypeAdapter

Lang = Literal["de", "fr", "en"]
Format = Literal["akn", "pdf", "html"]
LANGS: tuple[Lang, ...] = ("de", "fr", "en")

# What a server sends for the formats we expect. An error page instead of a PDF must not pass.
CONTENT_TYPES: dict[Format, tuple[str, ...]] = {
    "akn": ("application/xml", "text/xml", "application/octet-stream"),
    "pdf": ("application/pdf",),
    "html": ("text/html",),
}
SUFFIX: dict[Format, str] = {"akn": "xml", "pdf": "pdf", "html": "html"}


class DownloadError(RuntimeError):
    """A source could not be downloaded or is not what we expected."""


class Source(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    work: str
    lang: Lang
    kind: Literal["law", "ordinance", "directive", "notice", "faq", "page"]
    format: Format
    title: str
    short_title: str
    publisher: str
    url: str
    page_url: str
    version_date: date | None
    licence: str

    @property
    def file_name(self) -> str:
        return f"{self.work}.{self.lang}.{SUFFIX[self.format]}"


@dataclass(frozen=True)
class Download:
    source: Source
    content: bytes
    retrieved_at: datetime

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.content).hexdigest()


def parse_sources(text: str) -> list[Source]:
    sources = TypeAdapter(list[Source]).validate_python(yaml.safe_load(text))
    keys = [(s.work, s.lang) for s in sources]
    if len(set(keys)) != len(keys):
        raise ValueError("sources.yaml lists the same work and language twice")
    return sources


def load_sources() -> list[Source]:
    return parse_sources((resources.files("agent_ops") / "sources.yaml").read_text("utf-8"))


def download(source: Source, client: httpx.Client) -> Download:
    try:
        response = client.get(source.url)
        response.raise_for_status()
    except httpx.HTTPError as error:
        raise DownloadError(f"{source.url}: {error}") from error
    content_type = response.headers.get("content-type", "").split(";")[0].strip()
    if content_type not in CONTENT_TYPES[source.format]:
        raise DownloadError(f"{source.url}: unexpected content type {content_type!r}")
    return Download(source, response.content, datetime.now(UTC))


def fetch_all(
    sources: Iterable[Source], folder: Path, client: httpx.Client, *, refresh: bool = False
) -> list[Download]:
    """Download what is missing (everything with refresh) and remember when it was retrieved."""
    folder.mkdir(parents=True, exist_ok=True)
    for source in sources:
        if refresh or not (folder / source.file_name).exists():
            save(download(source, client), folder)
    return [load(source, folder) for source in sources]


def save(item: Download, folder: Path) -> None:
    record = {
        "url": item.source.url,
        "retrieved_at": item.retrieved_at.isoformat(),
        "sha256": item.sha256,
    }
    # The document comes last: if it exists, its record exists too.
    path = folder / item.source.file_name
    path.with_name(path.name + ".json").write_text(json.dumps(record, indent=2) + "\n", "utf-8")
    path.write_bytes(item.content)


def load(source: Source, folder: Path) -> Download:
    path = folder / source.file_name
    try:
        content = path.read_bytes()
        record = json.loads(path.with_name(path.name + ".json").read_text("utf-8"))
    except FileNotFoundError as error:
        raise DownloadError(f"{path} is missing: run 'agent-ops fetch' first") from error
    item = Download(source, content, datetime.fromisoformat(record["retrieved_at"]))
    if record["url"] != source.url:
        raise DownloadError(f"{path} was downloaded from another address: fetch with --refresh")
    if record["sha256"] != item.sha256:
        raise DownloadError(f"{path} was modified after the download")
    return item
