# 参考项目阅读台账

阅读日期：2026-11-28。设计项目的固定提交、文件与访问情况见 [设计调研](DESIGN_RESEARCH.md)。本文件记录功能实现参考。只研究结构和机制；没有把第三方题库、教材、文章、品牌或个人资料导入本站。许可证结论来自实际读取的仓库许可文本/README，适用于所读快照，后续复用必须重新核对。

## 知识管理与 Markdown

| 项目及实际文件 | 实际阅读得到的机制 | 采用与取舍 | 许可检查 |
| --- | --- | --- | --- |
| [Outline — server/models/Document.ts](https://github.com/outline/outline/blob/main/server/models/Document.ts) | 文档与集合结构同步在事务内进行；标题有边界；文档是可归档聚合；更新需保持树形结构 | 用 Content 聚合+独立版本记录+事务；不采用协同编辑、多租户、集合 ACL 的复杂部署 | `LICENSE` 为 BSL 1.1，并有限制 Document Service 的 Additional Use Grant；不复制源码 |
| [SiYuan — kernel/model/box.go](https://github.com/siyuan-note/siyuan/blob/master/kernel/model/box.go) | 笔记本保存 ID/name/icon/sort/closed；统计读取实际树/块与附件；读取时谨慎处理丢失配置，避免错误重建 | 学习分类树、附件与笔记生命周期；本站不引入块编辑数据库和同步协议 | AGPL-3.0-or-later，不复制实现 |
| [Joplin — packages/lib/models/Note.ts](https://github.com/laurent22/joplin/blob/dev/packages/lib/models/Note.ts) | 笔记 preview 字段与完整字段分离；移动笔记和软删除恢复有明确关系；保留用户时间与同步更新时间区别 | 采用列表投影、回收站、版本与附件引用；不引入多设备端到端同步 | 根许可 AGPL-3.0-or-later，子目录可能独立许可；logo 另有限制，无素材复用 |
| [react-markdown — lib/index.js](https://github.com/remarkjs/react-markdown/blob/main/lib/index.js) | AST 经处理后映射 React；raw HTML 可跳过；默认 URL transform 处理协议 | 统一 renderer，禁原始 HTML，安全 URL 与本地附件检查；外部图片需显式允许 | MIT |
| [CodeMirror — state/src/state.ts](https://github.com/codemirror/state/blob/main/src/state.ts) 与 [官方文档](https://codemirror.net/docs/) | EditorState 不可变，更新通过 Transaction；配置可用 Compartment 调整 | 使用 CodeMirror 6 原文编辑、快捷键和查找替换；预览与编辑分离，原文保存到后端 | MIT；官网抓取曾 403，实际阅读官方源码补足 |
| [Milkdown — packages/core/src/editor/editor.ts](https://github.com/Milkdown/milkdown/blob/main/packages/core/src/editor/editor.ts) | 编辑器以插件和上下文驱动，有明确 create/destroy 生命周期及状态 | 有价值的所见即所得候选；本项目要求可控 Markdown 原文与左右分栏，选择 CodeMirror，减少转换歧义 | MIT |

## 学习与间隔复习

| 项目及实际文件 | 机制与决策 | 许可 |
| --- | --- | --- |
| [Anki — pylib/anki/collection.py](https://github.com/ankitects/anki/blob/main/pylib/anki/collection.py) | 卡片更新交给 collection/backend；数据持久化和 UI 分离；学习记录与卡片调度独立。采用卡片/复习日志分离，不嵌入整个 Anki 桌面程序 | AGPLv3+，部分文件有单独许可，设计参考 |
| [Py-FSRS — fsrs/scheduler.py](https://github.com/open-spaced-repetition/py-fsrs/blob/main/fsrs/scheduler.py) | `review_card` 返回新 Card 和 ReviewLog；输入时刻与评分明确；期望保持率可配置；retrievability 为算法估计值 | MIT；直接使用已安装锁定版本，不手写伪 FSRS |
| [fsrs4anki — fsrs4anki_scheduler.js](https://github.com/open-spaced-repetition/fsrs4anki/blob/main/fsrs4anki_scheduler.js) | 保持率、最大间隔、长短期状态及 Again/Hard/Good/Easy 分离 | MIT；只交叉理解状态，不把浏览器调度脚本与 Python 调度混用 |

本项目的“掌握度”是用户反馈映射后的界面状态，FSRS 的 stability/difficulty/due 是调度参数，两者不能混称。保留每次真实评分与算法输出，统计不从随机数生成。

## OCR 与文件解析

| 项目及实际文件 | 实际观察与采用决策 | 许可检查 |
| --- | --- | --- |
| [PaddleOCR — paddleocr/_pipelines/ocr.py](https://github.com/PaddlePaddle/PaddleOCR/blob/main/paddleocr/_pipelines/ocr.py)；[3.x 文档](https://www.paddleocr.ai/latest/en/version3.x/pipeline_usage/OCR.html) | Pipeline 分检测、方向与识别，可用本地模型路径和 predict_iter。能力充足，但此交付无需整个 PaddleX pipeline，选已真实运行的轻量 CPU 替代 | Apache-2.0 |
| [RapidOCR — python/rapidocr/main.py](https://github.com/RapidAI/RapidOCR/blob/main/python/rapidocr/main.py)；实际安装包 `rapidocr_onnxruntime/main.py`、`config.yaml` | 检测框、文字、置信度与行方向分离；较新源码的类型与旧包输出不同。本项目锁定 1.4.4 并按其真实 tuple 接口适配，PP-OCRv4 检测/识别+方向模型随 wheel 本地提供 | Apache-2.0；模型不提交仓库，安装后本地运行 |
| [pypdfium2 — src/pypdfium2/_helpers/page.py](https://github.com/pypdfium2-team/pypdfium2/blob/main/src/pypdfium2/_helpers/page.py) | render 支持 scale/rotation/crop；为每页生成受像素上限约束的原图预览与 OCR 输入 | 项目/绑定存在 Apache/BSD 与构建第三方许可；按安装包保留其许可，不复制二进制 |
| [pypdf — pypdf/_page.py](https://github.com/py-pdf/pypdf/blob/main/pypdf/_page.py) | `extract_text` 从文本绘制命令提取，支持方向与布局参数；不会自动识别扫描图 | BSD-3-Clause；优先按页提取有效原生文本，缺失或异常页再 OCR |
| [Docling — docling/document_converter.py](https://github.com/docling-project/docling/blob/main/docling/document_converter.py) | 多格式 conversion pipeline、允许格式、页数/体积/ZIP 成员上限、进度 callback | MIT；适合后续复杂表格/版面扩展，当前仅 PDF/图片/Markdown/TXT，保留较小依赖面 |

没有宣称 PaddleOCR 与 RapidOCR 做过等规模准确率基准：本轮是源码/依赖比较，且对选择的 RapidOCR 完成真实输入验收。实际 OCR 误识别如 `RAII/RAlI` 留在校对结果中，并未通过预置文本替换。

## 面试知识体系

| 来源 | 实际阅读范围 | 组织方式借鉴 | 内容复用处理 |
| --- | --- | --- | --- |
| [CS-Notes](https://github.com/CyC2018/CS-Notes) | README 学习路线、算法/OS/网络/数据库/系统设计目录、License 段 | 大类知识树和主题索引 | README 标明 CC BY-NC-SA 4.0；不批量复制 |
| [Hello Algo](https://github.com/krahets/hello-algo) | `docs/chapter_array_and_linkedlist/array.md`、LICENSE | 概念、操作、代码、复杂度/图解逐层展开，适合多解法笔记 | CC BY-NC-SA 4.0；不复制教材图文 |
| [leetcode-master](https://github.com/youngyangyang04/leetcode-master) | README 快速入口、刷题路线、可折叠目录、模板与版权说明 | 将算法笔记按知识点与学习路线关联，不建设判题系统 | README 要求出处并禁止恶意搬运；未找到独立 LICENSE，不导入内容 |
| [doocs/leetcode](https://github.com/doocs/leetcode) | README 分类索引、专项专题与 LICENSE | 题目、解法、分类分层，可支持同题多解 | CC BY-SA 4.0；不复制题库 |
| [小林 coding](https://xiaolincoding.com/) | 实际页面导航、图解网络/系统/数据库/Agent 分区 | 技术知识与面试心得分开，实践问题可链接基础原理 | 仅结构参考，不下载付费/批量内容 |

默认八大方向来自用户任务书；没有以第三方网站目录覆盖用户的自定义分类能力。初始内容只有本项目原创演示或用户亲自录入/上传的资料。

## 工程资料

实际访问 [FastAPI security](https://fastapi.tiangolo.com/tutorial/security/)、[SQLAlchemy 2.0](https://docs.sqlalchemy.org/en/20/)、[SQLite FTS5](https://www.sqlite.org/fts5.html)、[Motion accessibility](https://motion.dev/docs/react-accessibility)、[TanStack Query overview](https://tanstack.com/query/latest/docs/framework/react/overview)、[Playwright docs](https://playwright.dev/docs/intro)。选择与兼容性记录见 [TECH_RESEARCH.md](TECH_RESEARCH.md)。

额外读取 [shadcn Button](https://github.com/shadcn-ui/ui/blob/main/apps/v4/registry/new-york-v4/ui/button.tsx)、[MotionConfig](https://github.com/motiondivision/motion/blob/main/packages/framer-motion/src/components/MotionConfig/index.tsx)、[Magic UI MagicCard](https://github.com/magicuidesign/magicui/blob/main/apps/www/registry/magicui/magic-card.tsx)；三个仓库许可文本均为 MIT。只把组件语义、焦点状态和 Motion 配置机制作为工程参考。
