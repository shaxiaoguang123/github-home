"""Validated request boundaries for the single-user workspace."""

from datetime import date, datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator, model_validator

Kind = Literal["article", "note", "project", "question", "algorithm", "interview", "page"]
Status = Literal["draft", "published", "archived"]
Visibility = Literal["private", "public"]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)


class Credentials(StrictModel):
    username: str = Field(min_length=2, max_length=80, pattern=r"^[\w.@-]+$")
    password: str = Field(min_length=1, max_length=1024)


class AccountChange(StrictModel):
    username: str | None = Field(default=None, min_length=2, max_length=80, pattern=r"^[\w.@-]+$")
    current_password: str = Field(max_length=1024)
    new_password: str | None = Field(default=None, min_length=10, max_length=1024)


class ContentIn(StrictModel):
    kind: Kind
    title: str = Field(min_length=1, max_length=500)
    body: str = Field(default="", max_length=2_000_000)
    answer: str = Field(default="", max_length=1_000_000)
    oral_answer: str = Field(default="", max_length=500_000)
    explanation: str = Field(default="", max_length=500_000)
    followups: str = Field(default="", max_length=500_000)
    code: str = Field(default="", max_length=500_000)
    personal_notes: str = Field(default="", max_length=500_000)
    pitfalls: str = Field(default="", max_length=500_000)
    category_id: int | None = None
    tags: list[str] = Field(default_factory=list, max_length=100)
    difficulty: Literal["easy", "medium", "hard"] = "medium"
    frequency: int = Field(default=3, ge=1, le=5)
    source: str = Field(default="", max_length=2000)
    visibility: Visibility = "private"
    status: Status = "draft"
    pinned: bool = False
    sort_order: int = 0
    extra: dict[str, Any] = Field(default_factory=dict)
    attachment_ids: list[int] = Field(default_factory=list, max_length=100)

    @field_validator("title")
    @classmethod
    def nonblank(cls, v):
        if not v.strip():
            raise ValueError("标题不能为空")
        return v.strip()

    @field_validator("tags")
    @classmethod
    def clean_tags(cls, v):
        if any(len(x.strip()) > 80 for x in v):
            raise ValueError("标签最多80字")
        return list(dict.fromkeys(x.strip() for x in v if x.strip()))

    @field_validator("extra")
    @classmethod
    def bounded_extra(cls, v):
        import json

        if len(json.dumps(v, ensure_ascii=False)) > 2_000_000:
            raise ValueError("扩展字段过大")
        return v


class ContentPatch(StrictModel):
    title: str | None = Field(default=None, min_length=1, max_length=500)
    body: str | None = Field(default=None, max_length=2_000_000)
    answer: str | None = Field(default=None, max_length=1_000_000)
    oral_answer: str | None = Field(default=None, max_length=500_000)
    explanation: str | None = Field(default=None, max_length=500_000)
    followups: str | None = Field(default=None, max_length=500_000)
    code: str | None = Field(default=None, max_length=500_000)
    personal_notes: str | None = Field(default=None, max_length=500_000)
    pitfalls: str | None = Field(default=None, max_length=500_000)
    category_id: int | None = None
    tags: list[str] | None = Field(default=None, max_length=100)
    difficulty: Literal["easy", "medium", "hard"] | None = None
    frequency: int | None = Field(default=None, ge=1, le=5)
    source: str | None = Field(default=None, max_length=2000)
    visibility: Visibility | None = None
    status: Status | None = None
    pinned: bool | None = None
    sort_order: int | None = None
    extra: dict[str, Any] | None = None
    attachment_ids: list[int] | None = Field(default=None, max_length=100)
    version: int | None = None


class PersonalPatch(StrictModel):
    favorite: bool | None = None
    wrong: bool | None = None
    mastery: int | None = Field(default=None, ge=0, le=3)
    notes: str | None = Field(default=None, max_length=500_000)


class BatchChanges(StrictModel):
    category_id: int | None = Field(None, gt=0, strict=True)
    tags: list[str] | None = Field(None, max_length=100)
    visibility: Visibility | None = None
    status: Status | None = None
    pinned: StrictBool | None = None
    sort_order: int | None = Field(None, strict=True)

    @model_validator(mode="before")
    @classmethod
    def explicit_nulls(cls, value):
        if isinstance(value, dict) and any(v is None for k, v in value.items() if k != "category_id"):
            raise ValueError("只有分类可以设置为空")
        return value


class BatchContent(StrictModel):
    ids: list[int] = Field(min_length=1, max_length=500)
    action: Literal["update", "delete", "restore"]
    changes: BatchChanges = Field(default_factory=BatchChanges)
    republish: StrictBool = False


class RestoreContent(StrictModel):
    republish: StrictBool = False


class PublicationFiles(StrictModel):
    attachment_ids: list[Annotated[int, Field(gt=0)]] = Field(min_length=1, max_length=100)
    version: int = Field(ge=1)


class ContentListItem(StrictModel):
    """Bounded list projection; editor/reader fields are fetched by item ID."""

    id: int
    kind: Kind
    title: str
    body: str = Field(max_length=320)
    is_summary: Literal[True] = True
    category_id: int | None
    category_name: str | None
    tags: list[str]
    difficulty: Literal["easy", "medium", "hard"]
    frequency: int
    visibility: Visibility
    status: Status
    pinned: bool
    sort_order: int
    deleted_at: str | None = None
    version: int | None = None
    created_at: str
    updated_at: str
    favorite: bool | None = None
    wrong: bool | None = None
    mastery: int | None = None
    review_due: str | None = None
    review_suspended: bool | None = None
    is_published_summary: bool | None = None
    legacy_public_note: bool | None = None
    extra: dict[str, str | list[str]]


AliasName = Annotated[str, Field(min_length=1, max_length=120)]


class CategoryIn(StrictModel):
    aliases: list[AliasName] = Field(default_factory=list, max_length=20)
    name: str = Field(min_length=1, max_length=120)
    parent_id: int | None = None
    color: str = Field(default="#2F7A63", pattern=r"^#[0-9a-fA-F]{6}$")
    icon: str = Field(default="folder", max_length=40)
    sort_order: int = 0


class CategoryPatch(StrictModel):
    aliases: list[AliasName] | None = Field(default=None, max_length=20)
    name: str | None = Field(default=None, min_length=1, max_length=120)
    parent_id: int | None = None
    color: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")
    icon: str | None = Field(default=None, max_length=40)
    sort_order: int | None = None


class TagIn(StrictModel):
    name: str = Field(min_length=1, max_length=80)
    aliases: list[str] = Field(default_factory=list, max_length=30)
    color: str = Field(default="#2F7A63", pattern=r"^#[0-9a-fA-F]{6}$")


class MergeIn(StrictModel):
    target_id: int


class OrderIn(StrictModel):
    ids: list[int] = Field(min_length=1, max_length=1000)


class PracticeIn(StrictModel):
    quotas: dict[int, int] = Field(default_factory=dict, max_length=100)
    order: Literal["default", "random", "sequential", "weak", "due"] = "default"
    clock: Literal["none", "up", "total", "single"] = "none"
    seconds: int = Field(1800, ge=1, le=28800)
    response: Literal["write", "oral", "read"] = "write"
    all_questions: bool = False
    accept_shortfall: bool = False

    @field_validator("quotas")
    @classmethod
    def valid_quotas(cls, v):
        if any(k <= 0 or n <= 0 for k, n in v.items()) or sum(v.values()) > 200:
            raise ValueError("分类配额须为正数，合计最多 200 题")
        return v

    project_id: int | None = None
    project_answer: Literal["any", "approved", "missing", "weak"] = "any"
    question_ids: list[int] = Field(default_factory=list, max_length=200)
    mode: Literal["random", "sequential", "recall", "focus", "selftest"] = "random"
    limit: int = Field(default=20, ge=1, le=200)
    category_ids: list[int] = Field(default_factory=list, max_length=100)
    tags: list[str] = Field(default_factory=list, max_length=100)
    difficulty: str | None = None
    frequency: int | None = Field(default=None, ge=1, le=5)
    favorite: bool = False
    wrong: bool = False
    new_only: bool = False
    due_only: bool = False


class PresetIn(StrictModel):
    name: str = Field(min_length=1, max_length=100)
    options: PracticeIn


class PracticePatch(StrictModel):
    position: int | None = Field(default=None, ge=0)
    status: Literal["active", "completed", "paused"] | None = None


class ReviewIn(StrictModel):
    rating: int = Field(ge=1, le=4)
    answer: str = Field(default="", max_length=500_000)
    duration_seconds: int = Field(default=0, ge=0, le=28800)
    request_id: str | None = Field(default=None, max_length=120)


class PracticeTimeIn(StrictModel):
    content_id: int = Field(gt=0)
    duration_seconds: int = Field(ge=0, le=28800)


class AnswerIn(StrictModel):
    expected_answer: str | None = Field(None, max_length=500_000)
    content_id: int
    answer: str = Field(default="", max_length=500_000)
    rating: int | None = Field(default=None, ge=1, le=4)
    duration_seconds: int = Field(default=0, ge=0, le=28800)


class ReviewPatch(StrictModel):
    suspended: bool | None = None
    due: datetime | None = None
    reset: bool = False
    confirm: bool = False


class PlanIn(StrictModel):
    title: str = Field(min_length=1, max_length=300)
    kind: Literal["long", "short"] = "long"
    body: str = Field(default="", max_length=500_000)
    reflection: str = Field(default="", max_length=500_000)
    parent_id: int | None = None
    category_id: int | None = None
    start_date: date | None = None
    end_date: date | None = None
    priority: Literal["low", "medium", "high"] = "medium"
    status: Literal["active", "completed", "archived"] = "active"
    visibility: Visibility = "private"
    extra: dict[str, Any] = Field(default_factory=dict)


class PlanPatch(StrictModel):
    title: str | None = Field(default=None, min_length=1, max_length=300)
    kind: Literal["long", "short"] | None = None
    body: str | None = Field(default=None, max_length=500_000)
    reflection: str | None = Field(default=None, max_length=500_000)
    parent_id: int | None = None
    category_id: int | None = None
    start_date: date | None = None
    end_date: date | None = None
    priority: Literal["low", "medium", "high"] | None = None
    status: Literal["active", "completed", "archived"] | None = None
    visibility: Visibility | None = None
    extra: dict[str, Any] | None = None


class TaskIn(StrictModel):
    preset_id: int | None = Field(None, gt=0)
    title: str = Field(min_length=1, max_length=300)
    body: str = Field(default="", max_length=500_000)
    plan_id: int | None = None
    parent_id: int | None = None
    content_id: int | None = None
    category_id: int | None = None
    status: Literal["todo", "doing", "done"] = "todo"
    priority: Literal["low", "medium", "high"] = "medium"
    due_date: date | None = None
    estimated_minutes: int = Field(default=25, ge=0, le=1440)
    recurrence: Literal["daily", "weekly"] | None = None
    sort_order: int = 0


class TaskPatch(StrictModel):
    preset_id: int | None = Field(None, gt=0)
    title: str | None = Field(default=None, min_length=1, max_length=300)
    body: str | None = Field(default=None, max_length=500_000)
    plan_id: int | None = None
    parent_id: int | None = None
    content_id: int | None = None
    category_id: int | None = None
    status: Literal["todo", "doing", "done"] | None = None
    priority: Literal["low", "medium", "high"] | None = None
    due_date: date | None = None
    estimated_minutes: int | None = Field(default=None, ge=0, le=1440)
    recurrence: Literal["daily", "weekly"] | None = None
    sort_order: int | None = None


class StudyIn(StrictModel):
    title: str = Field(default="专注学习", max_length=300)
    category_id: int | None = None
    task_id: int | None = None
    content_id: int | None = None


class StudyPatch(StrictModel):
    title: str | None = Field(default=None, max_length=300)
    elapsed_seconds: int | None = Field(default=None, ge=0, le=28800)
    note: str | None = Field(default=None, max_length=500_000)
    started_at: datetime | None = None


class BodyIn(StrictModel):
    body: str = Field(default="", max_length=1_000_000)


class FilePatch(StrictModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    is_public: bool | None = None
