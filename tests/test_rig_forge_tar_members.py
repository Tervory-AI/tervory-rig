"""Build-time archive extraction checks every member before anything is written."""
import importlib.util
import io
import tarfile
from pathlib import Path

import pytest

from agents.rig.forge import install_tools

# agents/rig/forge/gpu/ is a build folder beside the gpu.py module; load the script by path.
_SPEC = importlib.util.spec_from_file_location(
    "rig_install_sources", Path(__file__).resolve().parents[1] / "agents/rig/forge/gpu/install_sources.py")
install_sources = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(install_sources)


def archive(path: Path, entries: list[tarfile.TarInfo]) -> Path:
    with tarfile.open(path, "w:gz") as packed:
        for entry in entries:
            data = b"x" if entry.isfile() else None
            if data is not None:
                entry.size = len(data)
            packed.addfile(entry, io.BytesIO(data) if data is not None else None)
    return path


def member(name: str, kind: bytes = tarfile.REGTYPE, link: str = "") -> tarfile.TarInfo:
    entry = tarfile.TarInfo(name)
    entry.type = kind
    entry.linkname = link
    return entry


@pytest.mark.parametrize("check", [install_tools.checked_members, install_sources.checked_members])
def test_plain_tree_is_kept(tmp_path, check):
    path = archive(tmp_path / "ok.tar.gz", [member("tool", tarfile.DIRTYPE), member("tool/bin"),
                                           member("tool/link", tarfile.SYMTYPE, "bin"),
                                           member("tool/hard", tarfile.LNKTYPE, "tool/bin")])
    target = tmp_path / "out"
    with tarfile.open(path) as packed:
        names = [m.name for m in check(packed, target)]
        packed.extractall(target, members=check(packed, target), filter="data")
    assert names == ["tool", "tool/bin", "tool/link", "tool/hard"]
    assert (target / "tool/bin").read_bytes() == b"x"


@pytest.mark.parametrize("check", [install_tools.checked_members, install_sources.checked_members])
@pytest.mark.parametrize("entry", [
    member("../outside"),
    member("/etc/absolute"),
    member("tool/up", tarfile.SYMTYPE, "../../outside"),
    member("tool/abs", tarfile.SYMTYPE, "/etc/passwd"),
    member("tool/hard", tarfile.LNKTYPE, "../outside"),
    member("tool/device", tarfile.CHRTYPE),
    member("tool/pipe", tarfile.FIFOTYPE),
])
def test_escaping_or_special_member_stops_the_install(tmp_path, check, entry):
    path = archive(tmp_path / "bad.tar.gz", [member("tool", tarfile.DIRTYPE), entry])
    target = tmp_path / "out"
    with tarfile.open(path) as packed, pytest.raises(RuntimeError):
        check(packed, target)
    assert not target.exists()


@pytest.mark.parametrize("fetch", [install_tools.https_open, install_sources.https_open])
@pytest.mark.parametrize("url", ["file:///etc/passwd", "http://example.com/a.tar.gz", "ftp://example.com/a", None])
def test_only_https_artifacts_are_fetched(fetch, url):
    with pytest.raises(RuntimeError):
        fetch(url, timeout=1)


@pytest.mark.parametrize("fetch", [install_tools.https_open, install_sources.https_open])
def test_https_opener_has_no_file_or_plain_http_handler(fetch, monkeypatch):
    seen = []

    class Opener:
        def __init__(self):
            self.handlers = []

        def add_handler(self, handler):
            self.handlers.append(type(handler).__name__)

        def open(self, url, timeout):
            seen.append((url, timeout, self.handlers))
            return "response"

    module = install_tools if fetch is install_tools.https_open else install_sources
    monkeypatch.setattr(module.urllib.request, "OpenerDirector", Opener)
    assert fetch("https://example.com/a.tar.gz", timeout=5) == "response"
    url, timeout, handlers = seen[0]
    assert (url, timeout) == ("https://example.com/a.tar.gz", 5)
    assert {"ProxyHandler", "HTTPSHandler"} <= set(handlers)
    assert not {"FileHandler", "HTTPHandler", "FTPHandler", "DataHandler"} & set(handlers)
