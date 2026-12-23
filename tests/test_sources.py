from pathlib import Path

import httpx
import pytest
from pydantic import ValidationError

from agent_ops.sources import DownloadError, download, fetch_all, load, load_sources, parse_sources
from tests.conftest import make_source


def client(status: int = 200, content_type: str = "application/xml") -> httpx.Client:
    def respond(request: httpx.Request) -> httpx.Response:
        body = str(request.url).encode()
        return httpx.Response(status, content=body, headers={"content-type": content_type})

    return httpx.Client(transport=httpx.MockTransport(respond))


def test_the_shipped_list_is_valid() -> None:
    sources = load_sources()
    assert {s.lang for s in sources} == {"de", "fr", "en"}
    assert all(s.url.startswith("https://") and s.licence for s in sources)
    assert len({s.file_name for s in sources}) == len(sources)


def test_a_duplicate_or_unknown_entry_is_refused() -> None:
    entry = make_source().model_dump(mode="json")
    with pytest.raises(ValueError, match="twice"):
        parse_sources(str([entry, entry]))
    with pytest.raises(ValidationError):
        parse_sources(str([entry | {"lang": "it"}]))


@pytest.mark.parametrize(
    ("status", "content_type", "message"),
    [(404, "application/xml", "404"), (200, "text/html", "unexpected content type")],
)
def test_error_pages_are_not_stored(status: int, content_type: str, message: str) -> None:
    with pytest.raises(DownloadError, match=message):
        download(make_source(), client(status, content_type))


def test_files_are_downloaded_once_and_loaded_with_their_date(tmp_path: Path) -> None:
    first = fetch_all([make_source()], tmp_path, client())
    # A server that only fails proves that nothing is requested again.
    second = fetch_all([make_source()], tmp_path, client(500))
    assert second == first
    with pytest.raises(DownloadError, match="500"):
        fetch_all([make_source()], tmp_path, client(500), refresh=True)


def test_missing_modified_and_moved_files_are_reported(tmp_path: Path) -> None:
    source = make_source()
    with pytest.raises(DownloadError, match="is missing"):
        load(source, tmp_path)
    fetch_all([source], tmp_path, client())
    with pytest.raises(DownloadError, match="another address"):
        load(make_source(url="https://example.org/new.xml"), tmp_path)
    (tmp_path / source.file_name).write_text("changed")
    with pytest.raises(DownloadError, match="modified"):
        load(source, tmp_path)
