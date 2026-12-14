from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, JsonValue, TypeAdapter

from gsuid_core.logger import logger

from . import records
from .pack import get_tables
from .engine import DobBuildError
from ..api.model import Mode, RoleDetail, WeaponDetail


class WeaponSlot(StrEnum):
    MELEE = "近战"
    RANGED = "远程"
    SKILL = "同律"


# 角色 modes：前 8 个是角色槽，其后是中枢
_CHAR_SLOTS = 8


class _TraceEffect(BaseModel):
    grade: int
    attrs: dict[str, JsonValue]


_TRACE_EFFECTS = TypeAdapter(list[_TraceEffect])


def _base_skill_levels(role: RoleDetail) -> list[JsonValue]:
    # 展柜给出含溯源的等级，WASM 在基础等级上按已解锁根源加成。
    levels = [skill.level for skill in role.skills[:3]]
    table = get_tables().trace_effects_table()
    key = str(role.charId)
    effects = _TRACE_EFFECTS.validate_python(table[key]) if key in table else []
    for effect in effects:
        if effect.grade > role.gradeLevel:
            continue
        for index, stat in enumerate(("E技能等级", "Q技能等级", "P技能等级")[: len(levels)]):
            if stat in effect.attrs and isinstance(bonus := effect.attrs[stat], int):
                levels[index] -= bonus
    return [max(1, level) for level in levels]


def _mod_pairs(modes: list[Mode], missing: list[str]) -> list[JsonValue]:
    pairs: list[JsonValue] = []
    for mode in modes:
        if mode.id <= 0:
            continue
        if records.mod_record(mode.id) is None:
            missing.append(f"魔之楔 {mode.name}（id={mode.id}）")
            continue
        pairs.append([mode.id, mode.level or 0])
    return pairs


def _weapon_settings(prefix: str, weapon: WeaponDetail | None, missing: list[str]) -> dict[str, int]:
    if weapon is None:
        return {prefix: 0}
    if records.weapon_record(weapon.id) is None:
        # 新武器先于数据包上线：按空武器计算，面板显示「无法计算」
        missing.append(f"武器 {weapon.name}（id={weapon.id}）")
        return {prefix: 0}
    return {prefix: weapon.id, f"{prefix}Refine": weapon.skillLevel, f"{prefix}Level": weapon.level}


def role_settings(role: RoleDetail, weapons: dict[WeaponSlot, WeaponDetail]) -> dict[str, JsonValue]:
    """官方角色/武器详情 → 结算设置；未收录的魔之楔与武器跳过并记录日志。"""
    char = records.char_record(role.charId)
    if char is None:
        raise DobBuildError(f"角色 {role.charName}（id={role.charId}）未在数据包收录")

    missing: list[str] = []
    melee = weapons.get(WeaponSlot.MELEE)
    ranged = weapons.get(WeaponSlot.RANGED)
    skill = weapons.get(WeaponSlot.SKILL)
    settings: dict[str, JsonValue] = {
        "charLevel": role.level,
        "traces": role.gradeLevel,
        "charSkillLevel": _base_skill_levels(role),
        "auraMod": 0,
        "charMods": _mod_pairs(role.modes[:_CHAR_SLOTS], missing),
        "meleeMods": _mod_pairs(melee.modes if melee else [], missing),
        "rangedMods": _mod_pairs(ranged.modes if ranged else [], missing),
        "skillWeaponMods": _mod_pairs(skill.modes if skill else [], missing),
        **_weapon_settings("meleeWeapon", melee, missing),
        **_weapon_settings("rangedWeapon", ranged, missing),
    }
    aura = next((mode for mode in role.modes[_CHAR_SLOTS:] if records.mod_record(mode.id) is not None), None)
    if aura is not None:
        settings["auraMod"] = aura.id
    if missing:
        logger.warning(f"[DNA 面板] {role.charName} 有数据包未收录的条目，已跳过: {missing}")

    return settings
