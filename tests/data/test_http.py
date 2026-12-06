from pathlib import Path

import httpx
import pytest
import respx

from airport_agent.data.http import Fetcher, FetchError, cache_key

URL = "https://example.test/data.csv"


def make_fetcher(tmp_path: Path, attempts: int = 3) -> Fetcher:
    client = httpx.Client(transport=httpx.HTTPTransport(retries=0))
    return Fetcher(tmp_path, attempts=attempts, client=client)


@pytest.fixture(autouse=True)
def no_backoff_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda _seconds: None)


def test_cache_key_ignores_parameter_order() -> None:
    assert cache_key(URL, {"a": "1", "b": "2"}) == cache_key(URL, {"b": "2", "a": "1"})
    assert cache_key(URL, {"a": "1"}) != cache_key(URL, {"a": "2"})


@respx.mock
def test_download_writes_body_and_reuses_cache(tmp_path: Path) -> None:
    route = respx.get(URL).mock(return_value=httpx.Response(200, content=b"x,y\n1,2\n"))
    fetcher = make_fetcher(tmp_path)

    first = fetcher.download(URL, suffix=".csv")
    second = fetcher.download(URL, suffix=".csv")

    assert first == second
    assert first.read_bytes() == b"x,y\n1,2\n"
    assert route.call_count == 1


@respx.mock
def test_download_retries_transient_errors(tmp_path: Path) -> None:
    route = respx.get(URL).mock(
        side_effect=[httpx.Response(503), httpx.ConnectError("reset"), httpx.Response(200)]
    )
    fetcher = make_fetcher(tmp_path, attempts=3)

    fetcher.download(URL)

    assert route.call_count == 3


@respx.mock
def test_download_does_not_retry_client_errors(tmp_path: Path) -> None:
    route = respx.get(URL).mock(return_value=httpx.Response(404))
    fetcher = make_fetcher(tmp_path)

    with pytest.raises(FetchError, match="404"):
        fetcher.download(URL)
    assert route.call_count == 1
    assert not list(tmp_path.iterdir()), "failed downloads must not leave cache files"


@respx.mock
def test_download_gives_up_after_max_attempts(tmp_path: Path) -> None:
    route = respx.get(URL).mock(return_value=httpx.Response(502))
    fetcher = make_fetcher(tmp_path, attempts=2)

    with pytest.raises(FetchError):
        fetcher.download(URL)
    assert route.call_count == 2


@respx.mock
def test_exists_reports_head_status(tmp_path: Path) -> None:
    respx.head(URL).mock(return_value=httpx.Response(200))
    respx.head(URL + ".missing").mock(return_value=httpx.Response(404))
    fetcher = make_fetcher(tmp_path)

    assert fetcher.exists(URL)
    assert not fetcher.exists(URL + ".missing")
