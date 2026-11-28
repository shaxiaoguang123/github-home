# 独立安全复核与回归记录

复核日期：2026-11-28。范围是本地单管理员部署的备份恢复边界、恢复中断日志、PDF 预览资源边界和 OCR 日志；同时复用了导入集成测试中的权限、文件验证与事务用例。以下结论来自本次代码审查和实际执行，没有把静态阅读代称为攻击测试通过。

## 已发现并关闭的问题

| 问题 | 原因与影响 | 修复 | 实际回归 |
| --- | --- | --- | --- |
| ZIP 文件名规范化别名 | `uploads/probe.txt` 与 `uploads//probe.txt`、`uploads/./probe.txt` 在 ZIP 清单中不同，但写入时会落到相同路径，可能覆盖先校验的文件。 | 校验归档原始文件名必须与 `PurePosixPath(...).as_posix()` 完全一致；拒绝空、`.`、`..` 路径段，并保留绝对路径、反斜线、符号链接等限制。 | 为两种别名重新计算合法 SHA-256 清单，调用实际 `validate_backup`，两者均返回 422。 |
| 恢复日志路径过于宽泛 | 仅判断路径处于数据目录内，会把数据目录本身视为合法暂存目录；错误日志可能导致清理错误位置。 | 暂存目录必须是数据目录直属的 `.restore-<32位十六进制令牌>`；旧数据库、旧附件目录必须绑定同一令牌；拒绝符号链接及未知 phase。 | 数据目录本身、其他令牌、目录外路径、未知 phase 四种日志均在任何清理之前失败，保留哨兵文件。 |
| 备份数据库只比对列名 | 列名相同并不代表主键、约束、索引和外键相同；改动管理员单例 CHECK 的数据库仍可能被接受。 | 用应用模型创建可信内存库，比对 `table_xinfo`、外键、索引、CHECK 表达式，以及 FTS 配置和影子表结构。 | 把 `CHECK (id = 1)` 改为 `CHECK (id >= 1)`，同步重算归档哈希，实际验证拒绝 422。 |
| 极端 PDF 页面尺寸 | 未根据 MediaBox 缩放就渲染，可能为非常大的页面分配过量图像内存。 | 渲染前验证有限正尺寸，按最长边 2200 像素计算缩放；单份任务生成的预览文件总量限制为 128 MiB。 | 上传真实生成的 10,000,000 × 10,000,000 pt 空白 PDF，调用实际 PDFium 和 CPU OCR，输出尺寸不超过 2200，正常返回空白页提示。 |
| OCR 日志持续增长 | 后台 worker 标准输出追加到固定日志，长时间运行后无容量上限。 | 使用 `RotatingFileHandler`，单文件 2 MiB，保留 2 个轮转文件；日志仅记录任务编号和异常类型。 | 验证正式配置；用缩小的阈值触发真实轮转，产生的文件不超过 3 个。 |

恢复日志测试只在专用临时目录中运行，不对项目数据目录执行破坏性试验。数据库篡改测试会显式提交、执行 `PRAGMA wal_checkpoint(TRUNCATE)` 并关闭连接，然后检查**归档中的数据库**确实包含篡改后的 CHECK。这样避免修改仅停留在 WAL、实际测试了未变化数据库的假阳性。

## 执行结果

```bash
.venv/bin/pytest -q backend/tests/test_acceptance_security.py
```

实际结果：**10 passed，0 failed，0 skipped，8.65 s**。其中 1 个 `ocr` 标记用例包含真实 PDF 渲染和真实 CPU OCR，其余是资源边界、备份与恢复的安全回归。测试只产生 FastAPI/Starlette TestClient 的 httpx 弃用提示。

```bash
.venv/bin/ruff check --config backend/pyproject.toml \
  backend/app/imports.py backend/app/ocr_worker.py \
  backend/tests/test_imports.py backend/tests/test_acceptance_security.py \
  scripts/benchmark.py tests/fixtures/make_ocr_fixtures.py
```

实际结果：**All checks passed**。

## 导入链路关联证据

导入集成测试 `backend/tests/test_imports.py` 的 16 个真实测试验证了以下行为，详细结果与 OCR 原文见 [OCR_ACCEPTANCE_REPORT.md](OCR_ACCEPTANCE_REPORT.md) 和 [OCR_ACCEPTANCE_RESULTS.json](OCR_ACCEPTANCE_RESULTS.json)：

- 匿名访问导入任务和预览被拒绝；附件与页图由带权限的 API 返回。
- 上传文件校验类型与文件内容；损坏 PDF 保留失败状态，允许重试。
- 同一文件通过 SHA-256 复用已有导入任务；同一任务重复确认不生成重复内容。
- 用户确认前不写入正式题库；无效分类导致整批事务回滚。
- 导入内容默认为私有草稿；原始附件不会因为文字内容公开而同步公开。
- 自定义正则存在超时限制，取消不会被已运行页面的 checkpoint 覆盖。
- 独立 worker 子进程实际读取数据库队列；处理中任务在进程重启后可以重新排队。

## 适用范围

这次是针对真实发现的缺陷进行的独立验收复核，不构成对所有攻击方式的安全认证。归档哈希用于检出损坏和校验文件一致性，不是信任来源或数字签名；恢复操作仍需管理员会话与 CSRF 校验。部署面向个人本地使用，若开放到互联网，仍需按部署文档配置 HTTPS、访问边界和备份保存策略。

OCR 资源限制覆盖上传大小、页数、输出像素与预览/日志容量；识别速度、复杂版式正确率与任意恶意解析器输入不以本组小样本作无上限保证。图片、扫描 PDF 与混合 PDF 的真实处理结果单独记录，未使用固定文本替代识别。
