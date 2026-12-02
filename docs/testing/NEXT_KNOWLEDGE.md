# 本地证据检索与知识引用

## 离线研究检索

工作区普通搜索继续按字面匹配。研究来源选择会拆分中英文查询，在 SQLite FTS5 索引中查找不少于 3 字符的词，对 1–2 字符统一扫描现有索引行。两个候选集合各取至多 72 个内容。标题完全相同的可用内容优先，正文证据保留原文偏移、版本和 SHA-256，最多返回 16 条。答案来源仅限当前批准修订。删除和归档过滤在候选截断前执行，读取正文时再检查一次。

原实现为每个词发起一次数据库查询，单词候选按创建顺序截断。独立用例先创建 90 条标题与正文都包含 “OS” 的记录，再建标题恰为 “OS” 的资料。旧代码给出的第一条为内容 1，新实现返回目标内容 91。针对超过 8,000 字符的笔记，回归同时验证了末尾证据的偏移、摘要和恢复后可检索性。

## 排序与延迟

使用 `scripts/benchmark_retrieval.py` 将预标注资料写入临时 SQLite，通过应用的真实内容保存入口建立索引，再执行服务使用的 `local_search`。每份语料按管理者私有可读范围导入。逐查询预热一轮、计时三轮，去重后计算文档级宏平均 Recall@3、MRR@3、二值 nDCG@3。计时范围是本机 Python 调用至候选片段返回，排除建库、HTTP 和模型耗时。

| 预标注语料 | 版本 | 文档 / 查询 / 计时样本 | Recall@3 | MRR@3 | nDCG@3 | p50 / p95 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 研究包原创夹具 | d2764d4 | 36 / 24 / 72 | .9167 | .8958 | .8946 | 6.957 / 10.945 ms |
| 研究包原创夹具 | 本轮实现 | 36 / 24 / 72 | .9167 | .8958 | .8946 | 0.969 / 1.416 ms |
| 新增跨领域对照 | d2764d4 | 16 / 13 / 39 | .8462 | .8462 | .8462 | 3.618 / 13.747 ms |
| 新增跨领域对照 | 本轮实现 | 16 / 13 / 39 | .8462 | .8462 | .8462 | 0.713 / 1.060 ms |

研究包夹具的 SHA-256 为 `fdce735a31a4c9a3e88f2f38ccd3d2d3535bb00a06163b8a070ef7027dc709a1`。对照夹具在修改排序前写好并运行基线，SHA-256 为 `841561688262fb1ba67f5c6f82ac557f51ddb4a89cb28841be457ade39ccb29f`。小语料的短词分支需要扫描现有索引，毫秒值限于上述机器与语料。

曾实测加入文档频率、三元组与标题加权的版本，研究包 Recall@3 为 .9236，MRR@3 为 .8958，nDCG@3 降至 .8889。另一组更强的词长权重使三项降至 .8750、.8750、.8596。本轮保留原有词项计分，优化索引查询、候选截断及证据选择。对照中的两道完全改写问题仍未命中，后续语义召回需要另设有代表性的本地题集、质量目标和资源预算。当前实现可以完整离线运行。

可在项目根目录重测：

```sh
uv run --locked python scripts/benchmark_retrieval.py tmp/research-input/Margin-research-2026-12-01/evidence/ai-reference/experiments/retrieval_fixture.json --output tmp/retrieval-original.json
uv run --locked python scripts/benchmark_retrieval.py backend/tests/fixtures/retrieval_control.json --output tmp/retrieval-control.json
```

本机逐项排名与耗时位于 `tmp/learning-check/{retrieval,control}-{before,shipped}.json`。这些样例覆盖小规模的查询质量、版本与删除边界，尚无万条私有笔记的分位数数据。

## 私有引用与反向引用

内容编辑器和题目详情支持展开“知识引用与反向引用”，使用私有搜索选择目标、检查引用时的版本并移除引用。入链只读，可跳到来源。改名时实时显示新标题，变更标记区分被引用资料更新和本文更新。回收站内容显示原题名和状态，恢复后链接重新可用。新建编辑器第一次保存后取得稳定内容 ID，随后可管理引用。

- 后端先复现了两个故障：并发提交同一引用触发唯一约束；来源移入回收站后，移除边的请求在返回 404 前已经提交。修复后，两个并发 PUT 均返回同一条边及首次绑定的版本；已回收来源的 DELETE 返回 404 且继续保留引用。
- `uv run --locked pytest -q backend/tests/test_next_research.py backend/tests/test_next_knowledge.py` 在独立 SQLite 通过 19 项。覆盖匿名与 CSRF、去重、自引用、并发写、改名、双向版本、软删除、还原、批准答案的修订切换、精确标题与长文偏移。
- Chromium 使用同源生产前端与真实 SQLite，运行 `pnpm --dir frontend exec playwright test e2e/next_knowledge.spec.ts --project=chromium --workers=1`，4 项通过，27.0 秒。逐项检查 1440px、390px 的浅色和深色截图。浏览器从查找资料开始，实际创建引用、跳转入链、改名、回收、恢复和移除，验证视口没有横向溢出。原始截图位于 `tmp/learning-check/knowledge-visual/`。
