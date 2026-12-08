import json
import re
from typing import Annotated, Any, Literal
from urllib.parse import urlparse
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field, StrictBool, model_validator
from sqlalchemy.orm import Session

from .auth import require_admin
from .common import DEFAULT_SETTINGS, audit, get_settings
from .db import get_db
from .file_usage import profile_ids
from .models import Attachment, SiteSetting
from .schemas import StrictModel

router = APIRouter(prefix="/api/settings", tags=["settings"], dependencies=[Depends(require_admin)])

ModuleName = Literal[
    "home",
    "about",
    "projects",
    "articles",
    "notes",
    "questions",
    "algorithms",
    "interviews",
    "plans",
    "analytics",
    "pages",
]
HomeModule = Literal[
    "intro",
    "home",
    "about",
    "projects",
    "articles",
    "notes",
    "questions",
    "algorithms",
    "interviews",
    "plans",
    "analytics",
    "pages",
]
DashboardModule = Literal["today", "reviews", "heatmap", "goals", "recent"]
SettingText = Annotated[str, Field(max_length=100_000)]


class SettingsPatch(StrictModel):
    """Validate members as well as containers before persisting site settings."""

    site_name: SettingText | None = None
    description: SettingText | None = None
    nickname: SettingText | None = None
    bio: SettingText | None = None
    about: SettingText | None = None
    hero_title: SettingText | None = None
    hero_subtitle: SettingText | None = None
    avatar: SettingText | None = None
    logo: SettingText | None = None
    favicon: SettingText | None = None
    github: SettingText | None = None
    contact: SettingText | None = None
    footer: SettingText | None = None
    font: SettingText | None = None
    theme: Literal["light", "dark", "system"] | None = None
    motion: Literal["standard", "enhanced", "reduced", "low"] | None = None
    density: Literal["comfortable", "compact"] | None = None
    accent_color: Annotated[str, Field(pattern=r"^#[0-9a-fA-F]{6}$")] | None = None
    timezone: Annotated[str, Field(max_length=100)] | None = None
    review_retention: Annotated[float, Field(ge=0.7, le=0.99, strict=True)] | None = None
    review_daily_limit: Annotated[int, Field(ge=1, le=500, strict=True)] | None = None
    modules: dict[ModuleName, StrictBool] | None = None
    home_modules: list[HomeModule] | None = Field(None, max_length=100)
    nav_order: list[ModuleName] | None = Field(None, max_length=100)
    dashboard_modules: list[DashboardModule] | None = Field(None, max_length=100)
    skills: list[Annotated[str, Field(max_length=120)]] | None = Field(None, max_length=100)
    social_links: list[dict[str, Any]] | None = Field(None, max_length=30)
    education: SettingText | list[dict[str, Any]] | None = None
    navigation: list[dict[str, Any]] | None = Field(None, max_length=100)
    page_titles: dict[str, str] | None = None
    dashboard_sizes: dict[DashboardModule, Literal["normal", "wide"]] | None = None
    dashboard_range: Annotated[int, Field(ge=1, le=365, strict=True)] | None = None

    @model_validator(mode="before")
    @classmethod
    def reject_explicit_null(cls, values):
        if isinstance(values, dict) and any(value is None for value in values.values()):
            raise ValueError("设置字段不能为 null；清空文字或列表请使用空字符串或空列表")
        return values


def safe_url(value):
    if not value:
        return True
    if value.startswith("/api/files/") and re.fullmatch(r"/api/files/\d+/download", value):
        return True
    try:
        parsed = urlparse(value)
    except ValueError:
        return False
    return parsed.scheme in ("http", "https", "mailto") and bool(parsed.netloc or parsed.scheme == "mailto")


def safe_navigation_url(value):
    if (
        not isinstance(value, str)
        or not value
        or len(value) > 2000
        or "\\" in value
        or any(char.isspace() or ord(char) < 32 for char in value)
    ):
        return False
    if value.startswith("/"):
        return not value.startswith("//")
    try:
        parsed = urlparse(value)
    except ValueError:
        return False
    return parsed.scheme in ("http", "https") and bool(parsed.netloc)


def validate_configuration_extras(payload):
    if "navigation" in payload:
        entries = payload["navigation"]
        if not isinstance(entries, list) or len(entries) > 100:
            raise HTTPException(422, "导航最多100项")
        seen = set()
        for entry in entries:
            if not isinstance(entry, dict):
                raise HTTPException(422, "导航项目格式无效")
            key = entry.get("key")
            if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", key) or key in seen:
                raise HTTPException(422, "导航标识无效或重复")
            seen.add(key)
            for field, limit in (("label", 100), ("icon", 100), ("description", 1000)):
                if field in entry and (not isinstance(entry[field], str) or len(entry[field]) > limit):
                    raise HTTPException(422, "导航文字格式无效或过长")
            if "url" in entry and not safe_navigation_url(entry["url"]):
                raise HTTPException(422, "导航地址仅支持HTTP(S)或站内绝对路径")
            if "enabled" in entry and type(entry["enabled"]) is not bool:
                raise HTTPException(422, "导航启用状态须为布尔值")
            if "module" in entry and (
                not isinstance(entry["module"], str)
                or (entry["module"] and entry["module"] not in DEFAULT_SETTINGS["modules"])
            ):
                raise HTTPException(422, "导航关联模块无效")
    if "page_titles" in payload:
        titles = payload["page_titles"]
        if (
            not isinstance(titles, dict)
            or len(titles) > 100
            or any(
                not isinstance(key, str) or len(key) > 100 or not isinstance(value, str) or len(value) > 200
                for key, value in titles.items()
            )
        ):
            raise HTTPException(422, "页面标题配置无效")
    if "dashboard_sizes" in payload:
        sizes = payload["dashboard_sizes"]
        if (
            not isinstance(sizes, dict)
            or set(sizes) - set(DEFAULT_SETTINGS["dashboard_modules"])
            or any(value not in ("normal", "wide") for value in sizes.values())
        ):
            raise HTTPException(422, "工作台区域宽度无效")
    if "dashboard_range" in payload and (
        type(payload["dashboard_range"]) is not int or not 1 <= payload["dashboard_range"] <= 365
    ):
        raise HTTPException(422, "工作台统计范围应在1至365天之间")


@router.get("")
def read_settings(db: Session = Depends(get_db)):
    return get_settings(db)


@router.patch("")
def patch_settings(payload: SettingsPatch, db: Session = Depends(get_db)):
    payload = payload.model_dump(exclude_unset=True)
    allowed = set(DEFAULT_SETTINGS) | {"navigation", "page_titles", "dashboard_sizes", "dashboard_range"}
    if set(payload) - allowed:
        raise HTTPException(422, {"message": "不支持的设置字段", "fields": list(set(payload) - allowed)})
    if len(json.dumps(payload, ensure_ascii=False)) > 500_000:
        raise HTTPException(413, "配置过大")
    validate_configuration_extras(payload)
    current = get_settings(db)
    updated = {**current, **payload}
    for key in (
        "site_name",
        "description",
        "nickname",
        "bio",
        "about",
        "hero_title",
        "hero_subtitle",
        "avatar",
        "logo",
        "favicon",
        "github",
        "contact",
        "footer",
        "font",
    ):
        if key in payload and (not isinstance(payload[key], str) or len(payload[key]) > 100000):
            raise HTTPException(422, f"{key}格式无效")
    if updated["theme"] not in ("light", "dark", "system"):
        raise HTTPException(422, "主题无效")
    if updated["motion"] not in ("standard", "enhanced", "reduced", "low"):
        raise HTTPException(422, "动效设置无效")
    if updated["motion"] == "reduced":
        updated["motion"] = "low"
    if updated["density"] not in ("comfortable", "compact"):
        raise HTTPException(422, "密度设置无效")
    if not isinstance(updated["accent_color"], str) or not re.fullmatch(
        r"#[0-9a-fA-F]{6}", updated["accent_color"]
    ):
        raise HTTPException(422, "强调色应为HEX颜色")
    try:
        ZoneInfo(updated["timezone"])
    except (ZoneInfoNotFoundError, TypeError, ValueError):
        raise HTTPException(422, "时区无效")
    if (
        not isinstance(updated["review_retention"], (int, float))
        or not 0.7 <= updated["review_retention"] <= 0.99
    ):
        raise HTTPException(422, "目标记忆保持率应在0.70至0.99之间")
    if type(updated["review_daily_limit"]) is not int or not 1 <= updated["review_daily_limit"] <= 500:
        raise HTTPException(422, "每日复习量应在1至500之间")
    if "modules" in payload:
        if (
            not isinstance(payload["modules"], dict)
            or set(payload["modules"]) - set(DEFAULT_SETTINGS["modules"])
            or any(type(x) is not bool for x in payload["modules"].values())
        ):
            raise HTTPException(422, "模块设置无效")
        updated["modules"] = {**current["modules"], **payload["modules"]}
    for key, fid in profile_ids(payload).items():
        if not db.get(Attachment, fid):
            raise HTTPException(422, f"{key} 引用的本地附件不存在")
    for key in ("avatar", "logo", "favicon", "github"):
        if not safe_url(updated[key]):
            raise HTTPException(422, f"{key}链接协议不安全")
    if not isinstance(updated["social_links"], list) or len(updated["social_links"]) > 30:
        raise HTTPException(422, "社交链接格式无效")
    for link in updated["social_links"]:
        if not isinstance(link, dict) or not safe_url(str(link.get("url", ""))):
            raise HTTPException(422, "社交链接不安全")
    for key in ("home_modules", "nav_order", "dashboard_modules", "skills"):
        if not isinstance(updated[key], list) or len(updated[key]) > 100:
            raise HTTPException(422, f"{key}须为列表")
    if not isinstance(updated["education"], (str, list)):
        raise HTTPException(422, "教育经历须为Markdown或结构化列表")
    setting = db.get(SiteSetting, "site")
    if not setting:
        setting = SiteSetting(key="site", value=updated)
        db.add(setting)
    else:
        setting.value = updated
    audit(db, "settings.update", "settings", "site", {"keys": list(payload)})
    db.commit()
    return get_settings(db)
