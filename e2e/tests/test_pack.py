from __future__ import annotations

import io
import sys
import json
import types
import asyncio
import logging
import zipfile
from typing import Never, TypedDict
from pathlib import Path
from collections.abc import Iterator

import pytest

ROOT = Path(__file__).resolve().parents[2]
FIX = ROOT / "e2e" / "fixtures" / "settlement"
PACK_ZIP = FIX / "1.6.208.6" / "package.zip"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _stub_module(name: str, **attrs: object) -> None:
    if name not in sys.modules:
        module = types.ModuleType(name)
        module.__dict__.update(attrs)
        sys.modules[name] = module


# CI 只装插件依赖、没有宿主：补最小桩；mock 宿主已装时沿用宿主的
_stub_module("gsuid_core", __path__=[])
_stub_module("gsuid_core.logger", logger=logging.getLogger("dnauid-pack"))
_stub_module("gsuid_core.sv", Plugins=lambda **_kwargs: None)
if "gsuid_core.bot" not in sys.modules:
    _stub_module("DNAUID.utils.resource.RESOURCE_PATH", DOB_PATH=FIX)

from pydantic import JsonValue  # noqa: E402
from dna_builder_sdk import DobApiError, DataPackStore, GameDataClient  # noqa: E402
from dna_builder_sdk.data_pack import DATA_PACK_FORMAT_MAJOR  # noqa: E402

from DNAUID.utils.dob import pack  # noqa: E402


class _RemoteVersion(TypedDict):
    version: str
    major: int


def _pack_bytes(version: str, major: int = 2) -> bytes:
    manifest = {"version": version, "major": major, "builtAt": "2026-10-22T00:00:00Z", "modules": {}}
    buffer = io.BytesIO()
    with zipfile.ZipFile(PACK_ZIP) as source, zipfile.ZipFile(buffer, "w") as target:
        for entry in source.infolist():
            content = json.dumps(manifest).encode() if entry.filename == "manifest.json" else source.read(entry)
            target.writestr(entry, content)
    return buffer.getvalue()


class _FakeStore(DataPackStore):
    """远端列表与文件用本地样本，兼容检查、激活和加载走真实 SDK。"""

    def __init__(self, cache_dir: Path, remote: list[_RemoteVersion]) -> None:
        super().__init__(cache_dir=str(cache_dir))
        self.remote = remote
        self.packages = {entry["version"]: _pack_bytes(entry["version"], entry["major"]) for entry in remote}
        self.downloads: list[str] = []

    def _fetch_remote_versions(self) -> list[_RemoteVersion]:
        return self.remote

    def _fetch_to_file(self, url: str, dest: str, progress: object = None) -> None:
        filename = url.rsplit("/", 1)[-1]
        self.downloads.append(filename)
        Path(dest).write_bytes(self.packages[filename.removesuffix(".zip")])


def _offline(client: GameDataClient, dataset: str, *, page_size: int) -> Never:
    raise DobApiError("离线")


def _use_store(monkeypatch: pytest.MonkeyPatch, cache: Path, remote: list[_RemoteVersion]) -> _FakeStore:
    store = _FakeStore(cache, remote)
    monkeypatch.setattr(GameDataClient, "iter_all", _offline)
    monkeypatch.setattr(pack, "_store", store)
    monkeypatch.setattr(pack, "_active", None)
    return store


def _install(cache: Path, version: str, data: bytes) -> None:
    (cache / version).mkdir(parents=True)
    (cache / version / "package.zip").write_bytes(data)


def test_broken_local_pack_is_redownloaded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    data = PACK_ZIP.read_bytes()
    _install(tmp_path, "1.6.208.5", data)
    # 下载中断留下的半截包
    _install(tmp_path, "1.6.208.6", data[: len(data) // 2])
    store = _use_store(
        monkeypatch, tmp_path, [{"version": version, "major": 2} for version in ("1.6.208.6", "1.6.208.5")]
    )

    assert asyncio.run(pack.ensure_data_ready()) is None
    assert store.downloads == ["1.6.208.6.zip"]
    assert store.installed_versions() == ["1.6.208.6"]
    changed, _ = pack._sync()
    assert not changed
    assert store.downloads == ["1.6.208.6.zip"]


def test_versions_compare_numerically(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for version in ("1.6.208.9", "1.6.208.10"):
        _install(tmp_path, version, _pack_bytes(version))
    store = _use_store(
        monkeypatch, tmp_path, [{"version": version, "major": 2} for version in ("1.6.208.9", "1.6.208.10")]
    )

    assert pack._load_local()
    assert store.active_version == "1.6.208.10"
    changed, _ = pack._sync()
    assert not changed
    assert store.downloads == []


def test_local_unsupported_pack_uses_latest_compatible_cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for version in ("1.6.208.9", "1.6.208.10"):
        _install(tmp_path, version, _pack_bytes(version))
    _install(tmp_path, "1.6.208.11", _pack_bytes("1.6.208.11", DATA_PACK_FORMAT_MAJOR + 1))
    store = _use_store(monkeypatch, tmp_path, [])

    assert asyncio.run(pack.ensure_data_ready()) is None
    assert store.active_version == "1.6.208.10"
    assert 1501 in pack.get_tables().char_by_id
    assert store.downloads == []


def test_offline_modules_use_latest_compatible_remote_pack(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store = _use_store(
        monkeypatch,
        tmp_path,
        [
            {"version": "1.6.208.11", "major": DATA_PACK_FORMAT_MAJOR + 1},
            {"version": "1.6.208.9", "major": 2},
            {"version": "1.6.208.10", "major": 2},
        ],
    )

    changed, _ = asyncio.run(pack.sync())
    assert changed
    assert store.active_version == "1.6.208.10"
    assert store.downloads == ["1.6.208.10.zip"]
    assert 1501 in pack.get_tables().char_by_id


def test_module_snapshot_survives_failed_refresh_and_restart(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def pages(client: GameDataClient, dataset: str, *, page_size: int) -> Iterator[dict[str, JsonValue]]:
        yield {"total": 1, "items": [{"key": "1501", "data": {"id": 1501, "名称": "测试角色"}}]}

    store = _use_store(monkeypatch, tmp_path, [{"version": "1.8.1", "major": DATA_PACK_FORMAT_MAJOR + 1}])
    with monkeypatch.context() as online:
        online.setattr(GameDataClient, "iter_all", pages)
        changed, message = asyncio.run(pack.sync())
    assert changed and "gameData" in message
    assert not store.downloads
    assert not asyncio.run(pack.sync())[0]
    tables = pack.get_tables()
    store.remote[0]["version"] = "1.8.2"
    with pytest.raises(pack.DobPackError, match="离线"):
        asyncio.run(pack.sync())
    assert pack.get_tables() is tables

    monkeypatch.setattr(pack, "_active", None)
    assert pack._load_local()
    assert pack.get_tables().char_by_id[1501]["名称"] == "测试角色"
    assert "gameData" in pack.source_line()

    _install(tmp_path, "1.6.208.6", PACK_ZIP.read_bytes())
    snapshot = pack._snapshot_path()
    broken = pack._Snapshot.model_validate_json(snapshot.read_bytes())
    broken.tables["chars"] = {}
    snapshot.write_text(broken.model_dump_json(), encoding="utf-8")
    monkeypatch.setattr(pack, "_active", None)
    assert pack._load_local()
    assert "1.6.208.6" in pack.source_line()


def test_incompatible_download_preserves_loaded_pack(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _install(tmp_path, "1.6.208.10", _pack_bytes("1.6.208.10"))
    store = _use_store(monkeypatch, tmp_path, [{"version": "1.6.208.11", "major": 2}])
    store.packages["1.6.208.11"] = _pack_bytes("1.6.208.11", DATA_PACK_FORMAT_MAJOR + 1)
    assert asyncio.run(pack.ensure_data_ready()) is None
    tables = pack.get_tables()

    with pytest.raises(pack.DobPackError, match="需要更新 SDK"):
        asyncio.run(pack.sync())

    assert store.active_version == "1.6.208.10"
    assert pack.get_tables() is tables
    assert "1.6.208.10" in pack.source_line()
    assert (tmp_path / "1.6.208.10" / "package.zip").is_file()


@pytest.mark.parametrize("remote", [[], [{"version": "1.6.208.11", "major": DATA_PACK_FORMAT_MAJOR + 1}]])
def test_no_compatible_remote_is_reported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, remote: list[_RemoteVersion]
) -> None:
    store = _use_store(monkeypatch, tmp_path, remote)

    reason = asyncio.run(pack.ensure_data_ready())
    assert reason is not None and "远端没有兼容的数据包" in reason
    if remote:
        assert "离线" in reason
    assert store.downloads == []
