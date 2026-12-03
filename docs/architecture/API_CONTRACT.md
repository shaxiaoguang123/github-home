# API contract (implementation contract, 2026-11-28)

## Review suggestions

A draft may include a `detached_prose` gap with `block_ids`, `first_page` and `last_page`. These blocks remain unassigned until explicitly added. Existing review revision and confirmation checks apply. No database migration is required.

## Post-merge private workflows

Paths below omit `/api`. Existing session and mutation CSRF requirements apply.

* `POST /import/{job_id}/retry` can return a new job ID after confirmation. Follow the returned ID. Repeating the same scope reuses the child. A changed scope or stale duplicate selection can return 409. Reload and review before confirming.
* `GET /answers/{question_id}/suggestions?offset=0` recovers pending personal suggestions. Accept and reject remain explicit actions.
* `POST /ai/jobs/{id}/repeat-probe` returns the linked one-call check using current settings or the existing follow-up for that attempt.
* `GET /ai/evaluation/sources` lists confirmed document versions. `GET /ai/evaluation/sample` takes import_id, document_version, offset and limit (1–20). Preview is local. Only submitting an evaluation queues model requests. Expected ownership stays local. Scores count a misplaced block as both missing and extra.

All routes below are prefixed `/api`. JSON times are ISO-8601 UTC; dates are `YYYY-MM-DD` in the configured timezone. Private reads require a cookie session. All authenticated mutations require `X-CSRF-Token` from `/auth/me`. Lists return `{items,total}`. Errors have `{detail}` and appropriate HTTP status. Public endpoints use an explicit field whitelist.

## Authentication

- GET `/auth/status`: `{initialized,authenticated}`.
- POST `/auth/setup` and `/auth/login`: `{username,password}` -> `{username,csrf_token}` and HttpOnly `folio_session` cookie. First setup creates one administrator.
- GET `/auth/me`: `{username,csrf_token}`.
- POST `/auth/logout`: invalidates server session.
- PATCH `/auth/account`: `{username?,current_password,new_password?}`.

## Configuration / public

- GET/PATCH `/settings`: flat JSON; PATCH merges supplied fields. Key fields: `site_name,description,nickname,bio,about,hero_title,hero_subtitle,avatar,logo,favicon,github,contact,social_links,skills,education,footer,theme,accent_color,font,density,motion,timezone,modules,home_modules,nav_order,dashboard_modules,review_retention,review_daily_limit,navigation,page_titles,dashboard_sizes,dashboard_range`.
- `navigation` is an array of `{key,label?,url?,icon?,description?,module?,enabled?}`; keys are unique, links must use HTTP(S) or a root-relative path, and module names must exist. `page_titles` maps page keys to titles. `dashboard_sizes` maps dashboard module keys to `normal|wide`; `dashboard_range` is 1–365 days. `education` accepts Markdown text or structured entries. `motion` is `standard|enhanced|low` (`reduced` is accepted as an alias for `low`).
- GET `/public/settings`: presentation-only config; excludes review/dashboard settings.
- GET `/public/content` and `/public/content/{id}`: safe content; module must be open and item published+public.
- GET `/public/categories`, `/public/search?q=`; optional GET `/public/plans`, `/public/analytics` requires module enabled.

## Content

GET `/content?kind=question|note|article|project|algorithm|interview|page&q=&category_id=&tag=&difficulty=&mastery=&frequency=&favorite=&wrong=&status=&visibility=&deleted=false&page=1&page_size=30&sort=updated_at`.

`mastery` is 0–3; 0 includes contents with no personal state yet. `frequency` is 1–5. Sort options include `updated_at,created_at,title,sort_order,difficulty,frequency,mastery`; difficulty sorts easy → medium → hard, frequency high → low, mastery low → high. Pinned items remain first. Public endpoints do not support personal mastery filtering or ordering. Domain aliases `/questions`, `/notes`, `/algorithms`, `/interviews` support the same private list filters and CRUD while enforcing their content type.

POST `/content` fields:

```
kind,title,body,answer,oral_answer,explanation,followups,code,personal_notes,pitfalls,
category_id:null|int,tags:string[],difficulty:easy|medium|hard,frequency:1..5,source,
visibility:private|public,status:draft|published|archived,pinned:false,sort_order:0,
extra:{},attachment_ids:int[]
```

`extra` stores structured module-specific fields: project `cover,images,tech_stack,github_url,demo_url,project_status`; algorithm `problem_url,problem_number,time_complexity,space_complexity,solutions:[{title,language,approach,code,time_complexity,space_complexity}],insights,boundaries`; interview `company,position,date,round,format,result,questions,my_answers,unanswered,feedback,weaknesses,insights,next_steps,related_question_ids,related_task_ids`. Interview originals remain private; publication creates a separately editable sanitized interview-summary record through `/interviews/{id}/publish-summary`.

- GET/PATCH/DELETE `/content/{id}`. PATCH may include expected `version`; mismatches return 409. DELETE is soft delete.
- GET `/content/{id}/revisions`; POST `/content/{id}/restore/{revision_id}`.
- GET `/content/{id}/export`: Markdown download.
- POST `/content/{id}/duplicate`; POST `/content/{id}/restore-trash`; DELETE `/content/{id}/purge?confirm=true`.
- PATCH `/content/{id}/personal`: `{favorite?,wrong?,mastery?:0..3,notes?}`.
- POST `/content/batch`: `{ids,action:update|delete|restore,changes:{category_id,tags,visibility,status}}`.
- GET `/content/export?kind=&category_id=&format=markdown|json`: zip or JSON.
- POST `/interviews/{id}/convert-question`: `{title,body?,answer?,category_id?}`.
- POST `/interviews/{id}/create-task`: `{title,body?,plan_id?,due_date?}`.
- POST `/interviews/{id}/publish-summary`: `{title,body}` creates a separate public interview summary; does not expose the original record.

`attachment_ids` contains explicitly attached files. Inline local-file links are automatically tracked separately and released when removed from Markdown. Internal metadata keys beginning with `_` are server-owned and excluded from content responses.

Responses include content fields plus `id,created_at,updated_at,version,deleted_at,attachment_ids,favorite,wrong,mastery,review_due,review_suspended`.

## Categories / tags

- GET/POST `/categories`: `{name,parent_id?,color?,icon?,sort_order?}`.
- PATCH `/categories/{id}`: same fields; move through parent_id, no cycles.
- GET `/categories/{id}/impact`; DELETE `/categories/{id}?move_to=ID` (409 when populated without target).
- POST `/categories/{id}/merge`: `{target_id}`.
- POST `/categories/reorder`: `{ids}`.
- GET/POST `/tags`: `{name,aliases?,color?}`; PATCH/DELETE `/tags/{id}`; POST `/tags/{id}/merge`: `{target_id}`.

## Practice and FSRS

- POST `/practice`: `{mode:random|sequential|recall|focus|selftest,limit:20,question_ids:[],category_ids:[],difficulty?,frequency?,tags:[],favorite:false,wrong:false,new_only:false,due_only:false}`.
- GET `/practice`: sessions newest first; GET `/practice/{id}`: session fields + `questions:Content[],answers:PracticeAnswer[]`.
- Explicit `question_ids` are intersected with valid active questions and the remaining filters. Deleting a question removes it from unfinished queues while retaining past answers/review logs. `completed_count` counts the current queue; `historical_completed_count` preserves the count of recorded answers.
- PATCH `/practice/{id}`: `{position?,status?:active|completed|paused}`.
- POST `/practice/{id}/answer`: `{content_id,answer,rating?:1..4,duration_seconds?:0}`. Optional rating runs FSRS idempotently per session/question.
- GET `/reviews?scope=due|overdue|new|all|difficult|suspended&page=1&page_size=50` -> list of question content + due/card metadata. The `all` scope includes suspended cards so they can be resumed; due queues exclude them.
- POST `/reviews/{content_id}`: `{rating:1..4,answer?,duration_seconds?,request_id?}` -> `{content_id,due,mastery,wrong,card}`.
- GET `/reviews/{content_id}/history`; PATCH `/reviews/{content_id}` `{suspended?,due?,reset?:true,confirm?:true}`.

## Planning / tasks / time

- GET/POST `/plans`: `{title,kind:long|short,body?,reflection?,parent_id?,category_id?,start_date?,end_date?,priority:low|medium|high,status:active|completed|archived,visibility:private|public,extra:{}}`; GET/PATCH/DELETE `/plans/{id}`. `extra.related_question_ids` and `extra.related_note_ids` validate active contents of the stated kind. Legacy `related_content_ids` are validated and note/question entries are also normalized into typed lists. `extra.milestones` is `[{id,title,completed}]` (legacy multiline text is converted). GET includes `progress,total_tasks,completed_tasks,milestone_total,milestone_completed`: progress uses all tasks including child plans when present, otherwise explicit milestones, otherwise the plan's completion state. Public plan responses omit private reflections and all extra linkage metadata.
- GET `/tasks?status=&plan_id=&scope=today|upcoming|overdue|all`; POST `/tasks`: `{title,body?,plan_id?,parent_id?,content_id?,category_id?,status:todo|doing|done,priority:low|medium|high,due_date?,estimated_minutes:25,recurrence:null|daily|weekly,sort_order:0}`; PATCH/DELETE `/tasks/{id}`. Complete via `status:done`, generates next repeat only once.
- POST `/tasks/reorder`: `{ids}`.
- GET `/study`: session list; GET `/study/active`: session or null.
- POST `/study/start`: `{title?,category_id?,task_id?,content_id?}`; POST `/study/{id}/pause`, `/resume`, `/stop`; PATCH `/study/{id}` `{elapsed_seconds?,note?,title?,started_at?}` (manual corrections only ended sessions). A corrected start plus duration must not extend into the future; elapsed duration is bounded at eight hours.
- GET `/study/reflections?start=&end=`; PUT `/study/reflections/{date}`: `{body}`.
- GET `/study/export`: CSV download.
- GET `/analytics?days=365&category_id=`: true DB-derived aggregate. Fields: `summary:{questions,notes,algorithms,interviews,mastered,favorites,wrong,due,overdue,tasks_done,tasks_total,today_seconds,week_seconds,streak,review_count,unique_reviewed,practice_count}`, `heatmap:[{date,count,seconds,reviews,tasks}]`, `trend:[{date,seconds,reviews,questions,wrong}]`, `categories:[{id,name,total,mastered,seconds,reviews}]`, `mastery:[{name,value}]`, `goals:Plan[]`, `recent:LearningEvent[]`, `tasks:Task[]`, `review_completion:{done,due,ratio}`, `task_completion:{done,total,ratio}`.

## Files / imports / search / administration

- GET `/files?q=&orphaned=false`; POST `/files` multipart `file`; response `{id,name,mime_type,size,sha256,is_public,url,duplicate}`.
- GET `/files/{id}` metadata incl references; GET `/files/{id}/download` access-controlled; PATCH `/files/{id}` `{name?,is_public?}`; DELETE `/files/{id}?confirm=true` only if unreferenced; POST `/files/batch-delete` `{ids}`.
- GET `/import?limit=50&offset=0`; POST `/import` multipart `file` stores the private source and queues extraction/OCR. Identical file bytes return the existing job with `duplicate:true`. GET `/import/{id}` includes `status,progress,error,pages,raw_text,corrected_text,drafts,result_ids` and source metadata. States are `queued|processing|ready|failed|cancelled|imported`.
- GET `/import/{id}/pages/{number}` returns the authenticated page image; PATCH `/import/{id}` accepts `{corrected_text?,pages?:[{number,corrected_text}]}` and retains correction history. Failed jobs can be corrected manually.
- POST `/import/{id}/split` accepts `{mode:heading|numbered|qa|regex|manual|note,pattern?,text?,source_page?}` and creates editable draft previews. Manual selection can preserve a validated original page number. PATCH `/import/{id}/drafts` accepts `{drafts:[{title,body,answer,category_id,tags,difficulty,source_page,duplicate_id,action:new|skip|update,visibility,kind:question|note}]}`.
- POST `/import/{id}/confirm` accepts `{category_id?,tags:[],skip_duplicates:true,kind:question|note}` and commits the reviewed drafts in one transaction, preserving explicit original attachment references. Repeated confirmation is idempotent. POST `/import/{id}/cancel`; POST `/import/{id}/retry` accepts `{pages?:int[]}`. The worker recovers persisted processing claims after a restart and cannot overwrite a later cancellation with a stale checkpoint.
- GET `/search?q=&kind=&limit=30` global private search; GET `/public/search` filtered safe results. Return `{items,total,query}` results `{id,kind,title,excerpt,match_ranges,url}`. Highlight ranges are text offsets, never untrusted HTML.
- GET `/admin/audit?page=1&page_size=50`; POST `/admin/seed-demo` only explicitly on demand; GET `/health`.
- POST `/backup`: create full zip, returns `{filename,size,created_at,url}`; GET `/backup` list; GET `/backup/{filename}` download.
- POST `/backup/validate` multipart `file`: returns manifest validation report.
- POST `/backup/restore` multipart `file`, `confirm=RESTORE`: validates paths, hashes, schema, automatically backs up current data, replaces DB+attachments, invalidates sessions.

## Runtime / CLI

Repository root:

```
uv venv .venv --python 3.12
uv pip sync --python .venv/bin/python backend/requirements.lock
.venv/bin/alembic -c backend/alembic.ini upgrade head
PYTHONPATH=backend .venv/bin/python -m app.cli create-admin
.venv/bin/python -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
PYTHONPATH=backend .venv/bin/python -m app.cli seed-demo
PYTHONPATH=backend .venv/bin/python -m app.cli backup
PYTHONPATH=backend .venv/bin/python -m app.cli reset-password
```

`WORKSPACE_DATA_DIR` (or `DATA_DIR`) defaults to `<repo>/data`; optional `DATABASE_URL`; `COOKIE_SECURE=false` for local HTTP, `SESSION_HOURS=336`. `OCR_WORKER_ENABLED=0` disables app-owned worker (tests or separately managed worker). Production serves `frontend/dist` from FastAPI. No plaintext password CLI option. `ALLOWED_HOSTS` defaults to `localhost,127.0.0.1,[::1],testserver`; explicitly add a trusted deployment hostname when needed. `TRUSTED_ORIGINS` defaults to the two local Vite origins on port 5173; same-origin requests are accepted automatically.

## 私有模型连接

- `POST /api/ai/config/discover` 接受 `{provider, api_key?}`。草稿连接使用 `credential_ref: "direct"` 携带临时密钥，或使用已保存连接的引用。返回 `{models: string[]}`。查询只读取供应商目录的一批结果，手动输入其他模型 ID 始终可用。
- `POST /api/ai/config/models` 接受 `{provider, api_key, model}`。直填模式将密钥写入本工作区私有目录，SQLite 和响应只保存引用。相同请求重试可复用结果，碰撞或尝试覆盖已登记的连接返回 409。
- `PUT /api/ai/config/providers/{provider_id}/key` 接受 `{expected_ref, api_key}`。后端使用库中固定的协议与地址，过期引用返回 409。更新密钥使用新引用，历史任务保留原快照。
- 以上端点使用管理员会话、CSRF 和 `Cache-Control: no-store`。工作区下的 `.model-keys/` 权限为 0700，文件为 0600。配置导出和应用备份只包含引用，换机恢复后通过“管理连接 → 更换密钥”补录。
- 原有 `.api`、环境变量及本机免密方式继续可用。回退至不识别 `key:` 引用的旧版本前，应恢复升级前的完整数据备份或先在新版替换相关服务配置，同时保留新增学习数据。

### 模型推理强度

- `POST /api/ai/config/reasoning-options` 的请求体为 `{protocol, model_id}`，按协议和供应商模型 ID 返回 `{levels: string[]}`。该查询读取本地模型能力表，不触发推理。未收录的型号返回空列表。
- `GET /api/ai/config` 的 `reasoning_options` 按已登记模型的内部 ID 返回档位。创建或导入模型可指定 `model.reasoning_effort`。修改时使用 `PUT /api/ai/config/models/{model_id}/reasoning`，传入 `{reasoning_effort, expected_profile}`。过时快照返回 409，不支持的档位返回 422。
- `null` 恢复服务商默认，导出时省略字段。显式 `"none"` 保留在配置与实际请求中。任务入队时固定模型快照，变更只影响之后入队的任务。回退到不识别此字段的旧版之前，应在新版将各模型恢复为服务商默认并处理已有队列，或恢复匹配版本的备份。
