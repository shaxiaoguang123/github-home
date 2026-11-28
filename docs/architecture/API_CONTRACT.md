# API contract (implementation contract, 2026-11-28)

All routes below are prefixed `/api`. JSON times are ISO-8601 UTC; dates are `YYYY-MM-DD` in the configured timezone. Private reads require a cookie session. All authenticated mutations require `X-CSRF-Token` from `/auth/me`. Lists return `{items,total}`. Errors have `{detail}` and appropriate HTTP status. Public endpoints use an explicit field whitelist.

## Authentication

- GET `/auth/status`: `{initialized,authenticated}`.
- POST `/auth/setup` and `/auth/login`: `{username,password}` -> `{username,csrf_token}` and HttpOnly `folio_session` cookie. First setup creates one administrator.
- GET `/auth/me`: `{username,csrf_token}`.
- POST `/auth/logout`: invalidates server session.
- PATCH `/auth/account`: `{username?,current_password,new_password?}`.

## Configuration / public

- GET/PATCH `/settings`: flat JSON; PATCH merges supplied fields. Key fields: `site_name,description,nickname,bio,about,hero_title,hero_subtitle,avatar,logo,favicon,github,contact,social_links,skills,education,footer,theme,accent_color,font,density,motion,timezone,modules,home_modules,nav_order,dashboard_modules,review_retention,review_daily_limit`.
- GET `/public/settings`: presentation-only config; excludes review/dashboard settings.
- GET `/public/content` and `/public/content/{id}`: safe content; module must be open and item published+public.
- GET `/public/categories`, `/public/search?q=`; optional GET `/public/plans`, `/public/analytics` requires module enabled.

## Content

GET `/content?kind=question|note|article|project|algorithm|interview|page&q=&category_id=&tag=&difficulty=&favorite=&wrong=&status=&visibility=&deleted=false&page=1&page_size=30&sort=updated_at`.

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
- PATCH `/practice/{id}`: `{position?,status?:active|completed|paused}`.
- POST `/practice/{id}/answer`: `{content_id,answer,rating?:1..4,duration_seconds?:0}`. Optional rating runs FSRS idempotently per session/question.
- GET `/reviews?scope=due|overdue|new|all|difficult&page=1&page_size=50` -> list of question content + due/card metadata.
- POST `/reviews/{content_id}`: `{rating:1..4,answer?,duration_seconds?,request_id?}` -> `{content_id,due,mastery,wrong,card}`.
- GET `/reviews/{content_id}/history`; PATCH `/reviews/{content_id}` `{suspended?,due?,reset?:true,confirm?:true}`.

## Planning / tasks / time

- GET/POST `/plans`: `{title,kind:long|short,body?,reflection?,parent_id?,category_id?,start_date?,end_date?,priority:low|medium|high,status:active|completed|archived,visibility:private|public,extra:{}}`; GET/PATCH/DELETE `/plans/{id}`. GET response includes `progress,total_tasks,completed_tasks` calculated from tasks including child plans.
- GET `/tasks?status=&plan_id=&scope=today|upcoming|overdue|all`; POST `/tasks`: `{title,body?,plan_id?,parent_id?,content_id?,category_id?,status:todo|doing|done,priority:low|medium|high,due_date?,estimated_minutes:25,recurrence:null|daily|weekly,sort_order:0}`; PATCH/DELETE `/tasks/{id}`. Complete via `status:done`, generates next repeat only once.
- POST `/tasks/reorder`: `{ids}`.
- GET `/study`: session list; GET `/study/active`: session or null.
- POST `/study/start`: `{title?,category_id?,task_id?,content_id?}`; POST `/study/{id}/pause`, `/resume`, `/stop`; PATCH `/study/{id}` `{elapsed_seconds?,note?,title?,started_at?}` (manual corrections only ended sessions).
- GET `/study/reflections?start=&end=`; PUT `/study/reflections/{date}`: `{body}`.
- GET `/study/export`: CSV download.
- GET `/analytics?days=365&category_id=`: true DB-derived aggregate. Fields: `summary:{questions,notes,algorithms,interviews,mastered,favorites,wrong,due,overdue,tasks_done,tasks_total,today_seconds,week_seconds,streak,review_count,unique_reviewed,practice_count}`, `heatmap:[{date,count,seconds,reviews,tasks}]`, `trend:[{date,seconds,reviews,questions,wrong}]`, `categories:[{id,name,total,mastered,seconds,reviews}]`, `mastery:[{name,value}]`, `goals:Plan[]`, `recent:LearningEvent[]`, `tasks:Task[]`, `review_completion:{done,due,ratio}`, `task_completion:{done,total,ratio}`.

## Files / imports / search / administration

- GET `/files?q=&orphaned=false`; POST `/files` multipart `file`; response `{id,name,mime_type,size,sha256,is_public,url,duplicate}`.
- GET `/files/{id}` metadata incl references; GET `/files/{id}/download` access-controlled; PATCH `/files/{id}` `{name?,is_public?}`; DELETE `/files/{id}?confirm=true` only if unreferenced; POST `/files/batch-delete` `{ids}`.
- OCR `/import` contract is documented by OCR module author; files are private by default.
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
