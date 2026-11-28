import json
import re
from urllib.parse import urlparse
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from .auth import require_admin
from .common import DEFAULT_SETTINGS, audit, get_settings
from .db import get_db
from .models import SiteSetting

router = APIRouter(prefix="/api/settings", tags=["settings"], dependencies=[Depends(require_admin)])


def safe_url(value):
    if not value:
        return True
    if value.startswith("/api/files/") and re.fullmatch(r"/api/files/\d+/download", value):
        return True
    parsed = urlparse(value)
    return parsed.scheme in ("http", "https", "mailto") and bool(parsed.netloc or parsed.scheme == "mailto")


@router.get("")
def read_settings(db: Session = Depends(get_db)):
    return get_settings(db)


@router.patch("")
def patch_settings(payload: dict, db: Session = Depends(get_db)):
    allowed = set(DEFAULT_SETTINGS) | {"navigation", "page_titles", "dashboard_sizes", "dashboard_range"}
    if set(payload) - allowed:
        raise HTTPException(422, {"message": "不支持的设置字段", "fields": list(set(payload) - allowed)})
    if len(json.dumps(payload, ensure_ascii=False)) > 500_000:
        raise HTTPException(413, "配置过大")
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
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", updated["accent_color"]):
        raise HTTPException(422, "强调色应为HEX颜色")
    try:
        ZoneInfo(updated["timezone"])
    except (ZoneInfoNotFoundError, TypeError):
        raise HTTPException(422, "时区无效")
    if (
        not isinstance(updated["review_retention"], (int, float))
        or not 0.7 <= updated["review_retention"] <= 0.99
    ):
        raise HTTPException(422, "目标记忆保持率应在0.70至0.99之间")
    if not isinstance(updated["review_daily_limit"], int) or not 1 <= updated["review_daily_limit"] <= 500:
        raise HTTPException(422, "每日复习量应在1至500之间")
    if "modules" in payload:
        if (
            not isinstance(payload["modules"], dict)
            or set(payload["modules"]) - set(DEFAULT_SETTINGS["modules"])
            or any(type(x) is not bool for x in payload["modules"].values())
        ):
            raise HTTPException(422, "模块设置无效")
        updated["modules"] = {**current["modules"], **payload["modules"]}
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
