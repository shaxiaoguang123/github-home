from datetime import date, datetime

from fastapi import HTTPException
from sqlalchemy import select

from .db_types import as_utc
from .models import AuditLog, SiteSetting

DEFAULT_SETTINGS = {
    "site_name": "Margin · 页间",
    "description": "个人题库、技术笔记与 AI 研究工作台。",
    "nickname": "我的知识空间",
    "bio": "学习、记录与持续构建。",
    "about": "",
    "hero_title": "个人题库与\n知识工作台",
    "hero_subtitle": "把资料整理成题目，从原文核对答案，再用笔记和研究记录理解的过程。",
    "avatar": "",
    "logo": "",
    "favicon": "",
    "github": "",
    "contact": "",
    "social_links": [],
    "skills": [],
    "education": [],
    "footer": "Built with curiosity. Stay learning.",
    "theme": "system",
    "accent_color": "#2F7A63",
    "font": "system",
    "density": "comfortable",
    "motion": "standard",
    "timezone": "Asia/Shanghai",
    "modules": {
        "home": True,
        "about": True,
        "projects": True,
        "articles": True,
        "notes": True,
        "questions": False,
        "algorithms": False,
        "interviews": False,
        "plans": False,
        "analytics": False,
        "pages": True,
    },
    "home_modules": ["intro", "notes", "articles", "projects"],
    "nav_order": [
        "home",
        "about",
        "projects",
        "articles",
        "notes",
        "questions",
        "algorithms",
        "interviews",
        "plans",
    ],
    "dashboard_modules": ["today", "reviews", "heatmap", "goals", "recent"],
    "review_retention": 0.9,
    "review_daily_limit": 50,
}
KIND_MODULE = {
    "project": "projects",
    "article": "articles",
    "note": "notes",
    "question": "questions",
    "algorithm": "algorithms",
    "interview": "interviews",
    "page": "pages",
}


def aware(value):
    return as_utc(value)


def serialize(obj, exclude=()):
    data = {}
    for col in obj.__table__.columns:
        if col.name in exclude:
            continue
        value = getattr(obj, col.name)
        if isinstance(value, datetime):
            value = aware(value).isoformat()
        elif isinstance(value, date):
            value = value.isoformat()
        data[col.name] = value
    return data


def audit(db, action, entity, entity_id="", details=None):
    db.add(AuditLog(action=action, entity=entity, entity_id=str(entity_id), details=details or {}))


def get_settings(db):
    stored = db.get(SiteSetting, "site")
    values = dict(DEFAULT_SETTINGS)
    values["modules"] = dict(DEFAULT_SETTINGS["modules"])
    if stored and isinstance(stored.value, dict):
        values.update(stored.value)
        modules = stored.value.get("modules", {})
        values["modules"] = {
            **DEFAULT_SETTINGS["modules"],
            **(
                {
                    k: v if type(v) is bool else False
                    for k, v in modules.items()
                    if k in DEFAULT_SETTINGS["modules"]
                }
                if isinstance(modules, dict)
                else {k: False for k in DEFAULT_SETTINGS["modules"]}
            ),
        }
    # Old backups may predate strict member validation. Project safe navigation
    # without mutating stored user configuration or exposing private modules.
    for key, allowed in (
        ("home_modules", {"intro", *DEFAULT_SETTINGS["modules"]}),
        ("nav_order", set(DEFAULT_SETTINGS["modules"])),
        ("dashboard_modules", set(DEFAULT_SETTINGS["dashboard_modules"])),
    ):
        raw = values.get(key)
        values[key] = (
            list(dict.fromkeys(x for x in raw if isinstance(x, str) and x in allowed))
            if isinstance(raw, list)
            else list(DEFAULT_SETTINGS[key])
        )
    if not isinstance(values.get("skills"), list):
        values["skills"] = []
    else:
        values["skills"] = [x for x in values["skills"] if isinstance(x, str)]
    return values


def module_open(db, kind):
    return bool(get_settings(db)["modules"].get(KIND_MODULE.get(kind, kind), False))


def require_item(db, model, id):
    obj = db.get(model, id)
    if not obj:
        raise HTTPException(404, "记录不存在")
    return obj


def ensure_foreign(db, model, value):
    if value is not None and not db.get(model, value):
        raise HTTPException(422, "关联记录不存在")


def prevent_cycle(db, model, current_id, parent_id):
    visited = {current_id} if current_id else set()
    while parent_id is not None:
        if parent_id in visited:
            raise HTTPException(409, "不能形成循环层级")
        visited.add(parent_id)
        parent = require_item(db, model, parent_id)
        parent_id = parent.parent_id
        if len(visited) > 30:
            raise HTTPException(422, "层级最多30层")


def descendants(db, model, id):
    result, frontier = {id}, [id]
    while frontier:
        children = list(db.scalars(select(model.id).where(model.parent_id.in_(frontier))))
        frontier = [x for x in children if x not in result]
        result.update(frontier)
    return result


def taxonomy_key(name):
    import unicodedata

    normalized = " ".join(unicodedata.normalize("NFKC", name).casefold().split())
    return {
        "cpp": "c++",
        "c plus plus": "c++",
        "c++ 开发": "c++",
        "c++开发": "c++",
        "c++ 编程": "c++",
        "c++编程": "c++",
    }.get(normalized, normalized)
