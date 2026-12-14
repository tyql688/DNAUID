from __future__ import annotations

import shutil
import asyncio
import zipfile
from pathlib import Path
from datetime import datetime
from tempfile import TemporaryDirectory
from dataclasses import dataclass

from pydantic import Field, BaseModel, JsonValue, TypeAdapter
from dna_builder_sdk import ModuleStore, BackendClient, DataPackStore, GameDataClient
from dna_builder_sdk.errors import DobApiError
from dna_builder_sdk.data_pack import is_data_pack_major_supported
from dna_builder_sdk.calc.gamedata import OBJECT_TABLES, DATASET_DEFAULTS, TRANSCEND_MODULES, GameDataTables

from gsuid_core.logger import logger

from ..resource.RESOURCE_PATH import DOB_PATH


class DobPackError(RuntimeError):
    """数据包外部错误（网络 / 落盘 / 包格式），调用方只需 catch 这一种。"""


class _Version(BaseModel):
    version: str = Field(pattern=r"^\d+(?:\.\d+)*$")
    major: int | None = None

    @property
    def compatible(self) -> bool:
        return is_data_pack_major_supported(self.major, self.version)


class _Snapshot(BaseModel):
    revision: str = Field(pattern=r"^\d+(?:\.\d+)*$")
    fetched_at: str
    tables: dict[str, list[dict[str, JsonValue]] | dict[str, JsonValue]]


@dataclass(frozen=True, slots=True, kw_only=True)
class _ActiveData:
    tables: GameDataTables
    version: str
    timestamp: str
    game_data: bool = False


_VERSIONS = TypeAdapter(list[_Version])
_store = DataPackStore(cache_dir=str(DOB_PATH))
_active: _ActiveData | None = None
# 加载与下载都在这把锁下串行、放线程池跑；其余地方只读已加载的表引用
_lock = asyncio.Lock()
# 下载中断会留下半截 zip，读包时报 BadZipFile
_PACK_ERRORS = (DobApiError, zipfile.BadZipFile)


def get_tables() -> GameDataTables:
    """已加载的数据表；入口处须先 await ensure_data_ready()。"""
    if _active is None:
        raise DobPackError("DOB 数据包尚未加载")
    return _active.tables


def describe() -> str | None:
    """已加载数据包的版本、打包时间与条目数，未加载返回 None。"""
    data = _active
    if data is None:
        return None
    tables = data.tables
    counts = f"角色 {len(tables.chars)} / 魔之楔 {len(tables.mods)} / 武器 {len(tables.weapons)}"
    if data.game_data:
        return f"gameData（{data.timestamp} 同步，{counts}）"
    return f"v{data.version}（{data.timestamp} 打包，{counts}）"


def source_line() -> str:
    """出图页脚的数据来源行。"""
    data = _active
    if data is None:
        return "Data Source: DNA Builder (DOB)"
    if data.game_data:
        return f"Data Source: DNA Builder (DOB) | gameData: {data.timestamp}"
    return f"Data Source: DNA Builder (DOB) | Pack Version: {data.version}"


def _version_key(pack_version: str) -> tuple[int, ...]:
    # SDK 按字符串排序，1.6.208.10 会排到 1.6.208.9 前面
    return tuple(int(part) for part in pack_version.split(".") if part.isdigit())


def _load(pack_version: str) -> None:
    global _active
    manifest = _store.activate(pack_version)
    _active = _ActiveData(
        tables=_store.load_tables(), version=manifest["version"], timestamp=manifest["builtAt"][:16].replace("T", " ")
    )


def _snapshot_path() -> Path:
    return Path(_store.cache_dir) / "game-data.json"


def _game_data(snapshot: _Snapshot) -> _ActiveData:
    for key in DATASET_DEFAULTS:
        expected = dict if key in OBJECT_TABLES or key in TRANSCEND_MODULES else list
        if key not in snapshot.tables or not snapshot.tables[key] or not isinstance(snapshot.tables[key], expected):
            raise DobPackError(f"gameData 数据表缺失或格式错误：{key}")
    tables = GameDataTables.from_dict(snapshot.tables)
    return _ActiveData(tables=tables, version=snapshot.revision, timestamp=snapshot.fetched_at, game_data=True)


def _sync_modules(revision: str) -> None:
    global _active
    path = _snapshot_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    # gameData 没有整包版本号。用发布版本判断是否需要刷新，全部表拉齐后才替换离线快照。
    with TemporaryDirectory(dir=path.parent) as staging:
        modules = ModuleStore(GameDataClient(BackendClient()), cache_dir=staging)
        counts = modules.preload()
        if not all(counts.values()):
            raise DobPackError("gameData 返回了空数据集")
        snapshot = _Snapshot(
            revision=revision,
            fetched_at=datetime.now().strftime("%Y-%m-%d %H:%M"),
            tables=modules.load_tables().raw,
        )
        data = _game_data(snapshot)
        pending = Path(staging) / path.name
        pending.write_text(snapshot.model_dump_json(), encoding="utf-8")
        pending.replace(path)
    _active = data


def _load_local() -> bool:
    """离线加载本地最新兼容包；没有可用包或包已损坏时交给 _sync 下载。"""
    global _active
    if _active is not None:
        return True
    path = _snapshot_path()
    if path.is_file():
        try:
            _active = _game_data(_Snapshot.model_validate_json(path.read_bytes()))
        except (DobPackError, ValueError, OSError) as error:
            logger.warning(f"[DNA DOB] gameData 快照不可用：{error!r}")
    installed = _store.installed_versions()
    for version in sorted(installed, key=_version_key, reverse=True):
        if _active is not None and _version_key(_active.version) > _version_key(version):
            return True
        try:
            _load(version)
        except _PACK_ERRORS as error:
            if isinstance(error, DobApiError) and error.code == "unsupported_pack":
                logger.warning(f"[DNA DOB] 跳过不兼容的本地数据包 version={version}: {error!r}")
                continue
            logger.warning(f"[DNA DOB] 本地数据包不可用，等待重新下载 version={version}: {error!r}")
            return _active is not None
        return True
    return _active is not None


def _sync() -> tuple[bool, str]:
    try:
        # remote_versions() 已滤掉高版本整包，无法判断 gameData 是否需要更新。
        remote = _VERSIONS.validate_python(_store._fetch_remote_versions())
    except (DobApiError, ValueError) as error:
        raise DobPackError(f"数据包版本列表拉取失败：{error}") from error
    if not remote:
        raise DobPackError("远端没有兼容的数据包，请更新 DNAUID 后重试")
    newest = max(remote, key=lambda entry: _version_key(entry.version))
    if not newest.compatible:
        if _active is not None and _active.game_data and _active.version == newest.version:
            return False, f"DOB 数据已是最新，当前使用 {describe()}"
        try:
            _sync_modules(newest.version)
        except (DobApiError, OSError, ValueError, DobPackError) as error:
            if _active is not None:
                raise DobPackError(f"gameData 更新失败，继续使用 {describe()}：{error}") from error
            compatible = [entry.version for entry in remote if entry.compatible]
            if not compatible:
                raise DobPackError(f"远端没有兼容的数据包，gameData 同步失败：{error}") from error
            logger.warning(f"[DNA DOB] gameData 同步失败，下载兼容整包：{error!r}")
            return _sync_zip(max(compatible, key=_version_key))
        return True, f"DOB 数据已更新到 {describe()}"
    return _sync_zip(newest.version)


def _sync_zip(latest: str) -> tuple[bool, str]:
    # 按实际加载的版本判断：本地同版本的包损坏时会重新下载覆盖
    if _active is not None and not _active.game_data and _active.version == latest:
        return False, f"DOB 数据包已是当前 SDK 支持的最新版本（v{latest}）"
    try:
        _store.download(latest)
        _load(latest)
    except _PACK_ERRORS as error:
        raise DobPackError(f"数据包更新失败：{error}") from error
    for old in _store.installed_versions():
        if old != latest:
            shutil.rmtree(Path(_store.cache_dir) / old)
    return True, f"DOB 数据包已更新到 {describe()}"


async def sync() -> tuple[bool, str]:
    """检查并下载最新数据包，返回 (是否更新, 提示)。"""
    async with _lock:
        return await asyncio.to_thread(_sync)


async def load_local() -> None:
    """加载本地已有的数据包（不联网）。"""
    async with _lock:
        await asyncio.to_thread(_load_local)


async def check_update(trigger: str) -> None:
    """后台检查更新：失败只记日志，不影响已有数据的使用。"""
    try:
        changed, message = await sync()
    except DobPackError as error:
        logger.warning(f"[DNA DOB] {trigger}失败（不影响使用）: {error!r}")
        return
    if changed:
        logger.info(f"[DNA DOB] {message}（{trigger}）")


async def ensure_data_ready() -> str | None:
    """计算前调用：本地有包直接加载，没有就下载；可用返回 None，否则返回给用户的提示。"""
    if _active is not None:
        return None
    async with _lock:
        try:
            if not await asyncio.to_thread(_load_local):
                await asyncio.to_thread(_sync)
        except DobPackError as error:
            return f"DOB 数据包初始化失败：{error}"
    return None
