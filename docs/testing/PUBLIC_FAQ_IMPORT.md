# 公开 FAQ 导入验收

两份输入来自作者已编写并公开的问答。Go 取 Types 到 Concurrency 的连续五节，共 36 题。Python 取 3.13.5 的完整 Design and History FAQ，共 28 题，以纯文本导入其 reStructuredText 原始行。输入保留段落、原始代码和换行。Go 的节标题、Python 的页头、标题下划线与独立锚点按来源结构标记为版式块。公开资料的版本、取样起止、原始及导入 SHA-256、题干与答案起止行预先写入 [固定参考](PUBLIC_FAQ_FIXTURES.json)。

- Go FAQ 内容许可为 CC BY 4.0，代码许可见原站说明。选用 Go 官方网站源码修订。 [Go FAQ](https://go.dev/doc/faq) · [源码](https://github.com/golang/website/blob/4442517f30af4a467ed3ae6477f428523546470c/_content/doc/faq.md#L507-L1405) · [Go 许可](https://go.dev/doc/copyright)
- Python FAQ 来自 CPython 3.13.5 开发者文档。文档许可与代码示例附加许可见 Python 官方说明。 [版本化源码](https://github.com/python/cpython/blob/6cb20a219a860eaf687b2d968b41c480c7461909/Doc/faq/design.rst) · [Python 许可](https://docs.python.org/3.13/license.html)

题目按首块一对一计分。题干和答案都比较完整的有序来源块序列。每个正确题干最多贡献一个命中，重复提取增加预测分母。漏题计入答案准确率的分母。自动入库以题干和答案都匹配的入库结果计数。主分类按来源技术域统计，等价别名和标签需要另行人工复核。入库错配、重复入库和版式块误入任一题都会使本项验收失败。

### 复现

按固定参考里的两个 `source` 地址下载原始资料到受 Git 忽略的目录。每次运行用临时 SQLite 和独立上传目录，启用 Markdown 格式审查，设为只有 Python 类别，Go 资料可触发新增分类。处理器读取来源快照并逐行核对，再发出模型请求。仅处理摘要完全匹配的公开文件。

~~~bash
uv run python scripts/v3_import_pilot.py --live-api2 --api-file "$PRIVATE_API" \
  --python-only --public-faq go tmp/public-faq/go-faq.upstream.md
uv run python scripts/v3_import_pilot.py --live-api2 --api-file "$PRIVATE_API" \
  --python-only --public-faq python tmp/public-faq/python-design.upstream.rst
~~~

本项考察两种文本输入。扫描、双栏、跨页面、带图与无答案样本由其他档案计量。这 64 道题来自两个上游文档，重复运行同一来源只计稳定性。公开原文和完整模型回执留在本地，保留可复核的行号和无正文的统计。
