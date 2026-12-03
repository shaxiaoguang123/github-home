# main 合并后验收

[PR #2](https://github.com/shaxiaoguang123/github-home/pull/2) 合并点为 `b40186e`。核对时 GitHub 其余四个分支均为该提交的祖先。原分支保留。本轮沿用 0007，无新迁移。回退时先停服务并备份当前数据，在独立目录检出合并点或本地 `codex/pre-review-fixes-b40186e`，用副本验证。旧界面无法展示新增评分，旧代码也会带回下列问题。

## 九项回归

| 场景 | 验收条件 |
| --- | --- |
| 研究完成 | 在读取期间提交真实 worker 结果，详情不会同时返回已完成和空报告。保留原先失败的 390 深色用例 |
| 部分入库后重识别 | 复用附件、继承页范围、打开新任务，原来源与收据仍可读 |
| 缩短题名 | 从正式题库读回原单行条件 |
| 两份资料先后确认 | 刷新重算匹配，确认时若候选变化返回 409。保留旧收据重放。精确匹配无法覆盖所有语义改写 |
| 提示词保存 | 延迟保存响应并继续输入，保留后续修改。切换、刷新与版本差异均可检查 |
| 推理模型 | Chat 请求对已识别的推理系列使用 max_completion_tokens，包括未指定强度时。兼容模型保留旧参数。请求断言使用供应商边界夹具 |
| 能力检测 | 耗尽次数后可单独发起一次新检测。重复提交返回同一后续任务，保留旧记录 |
| 个人答案建议 | 刷新仍能找到待处理任务，采纳生成新版本，已处理项退出列表 |
| 历史恢复 | 用 e864c95、02371df 的原版 CLI 生成 0002 和 0003 备份，在隔离目录恢复到 0007，核对内容、附件、完整性、外键及登录失效 |

## 真实教材与提示词对照

沿用[导入评测](PRODUCT_INGESTION.md)的 OpenIntro 印刷页 289、293。页内题目与脚注在长度及块数允许时一起处理。重试明确保留非相邻答案范围。早期试跑分别为 1/3 和 3/3，随后调整重试指令。固定策略后用 local-api2 的 gpt-6-luna 连跑三次，未人工修正。命令为 `uv run --locked python scripts/run_v2_extraction_eval.py --source-data <隔离目录> --import-id 1 --first-page 1 --last-page 2 --mode standard --structured-only --out <新目录>`。

| 轮次 | 题首 | 答案块完全一致 | 调用 | tokens | 结构失败重试 |
| --- | --- | --- | --- | --- | --- |
| 1 | 3/3 | 3/3 | 3 | 15932 | 1 |
| 2 | 3/3 | 3/3 | 2 | 10533 | 0 |
| 3 | 3/3 | 2/3 | 3 | 15657 | 1 |

旧策略同题为 1/3。第三轮 7.48 多收一段正文。三轮重复使用同三题，不能推算其他资料准确率。另复测印刷页 287 的一题，答案完整，1 次调用，4422 tokens。正式入库仍需人工确认。

单独在隔离库核对并确认第二轮三题，再用提示词评测读取已选原始块。真实 worker 调用一次，1849 tokens，题首 3/3，答案无漏配、多配或错配。该样本没有跨页题。取样排除了未选择的正文，只衡量给定块的归属。浏览器两页 PDF 用例另用受控 HTTP 返回错配，验证跨页分母、发送前预览和评分展示。原始输入、密钥和截图留在 Git 外。

## 工程验收

本轮针对导入、个人建议、提示词和样本评测查看 Chromium 截图，覆盖 1920×1080、1440×900、1366×768、768×1024、390×844 的明暗主题。修复样本长文本无法键盘滚动后复查。全站历史人工检查范围见[产品发布](PRODUCT_RELEASE.md)。

在应用提交 `f90a8ea` 上运行 `bash scripts/test.sh --ocr`，Ruff、TypeScript、ESLint 和生产构建通过。后端常规 244 项、独立 CPU OCR 11 项、前端 Vitest 63 项全部通过。`uv run --locked python scripts/content_contract.py --check` 与 `git diff b40186e --check` 通过。早期 Vitest 有一项重试夹具缺少返回任务 ID，补齐响应并保留原断言后通过。提示词相关四个 Chromium 文件单独运行 7 项通过。持续集成状态以[主分支运行记录](https://github.com/shaxiaoguang123/github-home/actions/workflows/ci.yml?query=branch%3Amain)为准。

最终在 `f693008` 上用独立 SQLite 运行 `E2E_SUITE=flows E2E_EVIDENCE_DIR="$PWD/tmp/main-review/flows" pnpm --dir frontend exec playwright test`。Chromium 92 项通过，3 项按配置跳过，分别为真实模型 Markdown 选区、教材转写和单页视觉复核。另行选择导入恢复、个人建议、提示词、样本、答案库和研究六个文件，13 项通过，包含原先失败的 390 深色场景。这 13 项与完整流程重叠。

[GitHub Actions 本次运行](https://github.com/shaxiaoguang123/github-home/actions/runs/47028414694) 的 Ubuntu 功能组和视觉组均成功。运行器提示部分 Action 仍声明 Node 20，当前已由平台改用 Node 24。后续仅补记验收结果。体验版在 28181 使用独立数据目录，核对了生产入口、静态资源、数据库健康状态及新增接口。原个人目录未迁移。
