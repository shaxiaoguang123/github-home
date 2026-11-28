# 设计调研与落地决策

调研日期：2026-11-28。范围是信息结构、排版与实现方式，第三方文字、头像、项目截图、品牌均不进入本项目。这里记录的是实际访问及源码阅读；应用自己的浏览器视觉验收另见 `docs/testing/VISUAL_REVIEW.md`。

## 访问证据

对用户指定地址实际发起 HTTP 读取：EXIST-D、Linear、antfu.me、GSAP、Siteinspire、Awwwards 返回 200；innei.in 返回 403，Motion Primitives 返回 403，nim.ibelick.dev 返回 503。对后三者没有把访问失败称为完成页面视觉审查，而是读取对应 GitHub 源码。源码通过独立浅克隆读取，不被拷入交付仓库。

| 参考 | 实际阅读的源文件与版本 | 核心观察 | 本项目采用 / 不采用 |
| --- | --- | --- | --- |
| [EXIST-D](https://github.com/EXIST-D/exist-d.github.io) | `1350825a59f29c6fe0d130a2841e3d37c1ac49b7`；`DESIGN.md`、`src/components/SiteHeader.astro`、`SiteSearch.astro`、`src/styles/header.css`、`home.css`、`package.json` | Astro 内容集合；公开导航预览按分类组织最近内容；搜索只索引非草稿；纸边使用确定性多边形；窄正文与非对称首页 | 采用暖白/墨绿基调、编辑式层级、真实分类预览、手绘下划线、阅读宽度；不照搬头像、首屏文案、静态收藏机制 |
| [Shiro](https://github.com/Innei/Shiro) | `891bb24cd59aff7c9baaf4d9a3579ca4275da3b7`；`apps/web/src/components/layout/header/Header.tsx`、`components/ui/theme-switcher/ThemeSwitcher.tsx`、`LICENSE`、`ADDITIONAL_TERMS.md` | Header 按 logo/中心/动作分区；响应式抽屉；主题具有浅/系统/深三态；主题过渡以能力检测降级 | 采用导航分区、纸质阅读、清晰三态主题；独立实现，不复用 AGPL 加额外商业限制的源码 |
| [Nim](https://github.com/ibelick/nim) | `f797dc5f2689a5e28bd9d6d93b767e9fbbd10bec`；`app/page.tsx`、`package.json`、`README.md`、`components/ui/morphing-dialog.tsx` | Next.js 15 / React 19 / Motion；内容区有次序入场；项目媒体从小块共享布局扩大成 Dialog；正文仍是主体 | 采用轻量错峰入场与项目内容的展开关联；不用持续自动播放的视频和大量模糊动画；其自身未找到许可文件，保持独立实现 |
| [Motion Primitives](https://github.com/ibelick/motion-primitives) | `120f64f6ca60348e251f929e9c81f11ccbe45eda`；`components/core/text-effect.tsx`、`animated-background.tsx`、`morphing-dialog.tsx`、`magnetic.tsx`、`animated-number.tsx`、`scroll-progress.tsx`、`LICENCE.md` | 动效是小型语义组件；共享 `layoutId`；弹簧数值显示；焦点循环与 Escape 处理；事件监听器清理 | 借鉴组件分层；把动效参数统一到 tokens；读题与编辑使用更短过渡；MIT 许可，若直接复制需保留声明，本项目未拷贝整段组件 |
| [Linear](https://linear.app/) | 实际读取首页的工作区、状态列、计划、项目、文档与快捷入口结构 | 任务状态和工作区信息分层清晰；列表密度高于营销首页；状态与标签比装饰重要 | 工作台使用固定导航、清晰标题与紧凑任务行；不采用多团队、付费、AI/代理流程，不复制品牌 |
| [antfu.me](https://github.com/antfu/antfu.me) | `77e870ee3f68d0c99783ed49ae83da7abb61e81e`；`src/components/NavBar.vue`、`package.json`、`LICENSE` | Vue/Vite SSG；导航文本在移动端变为图标；回顶部随滚动显示；内容入口明确 | 采用阅读优先与小屏收敛；避免不带可访问名称的纯图标；MIT，仅设计参考 |

## 原创视觉系统

许可补充：EXIST-D 的所读 `package.json` 声明 ISC，但此快照没有单独 LICENSE 文件；不将该元数据自动扩展为个人文章、头像与媒体素材的授权。本项目只提炼交互/排版原则并独立实现。Linear、GSAP、Siteinspire 和 Awwwards 的网站访问用于观察，不视为获得其代码、字体或品牌素材的复用许可。

公开区采用长标题、简短自我介绍、项目索引和近期文章。未知个人信息保持可编辑的空状态，原创演示数据显著标注为演示。私有区围绕“今天学习什么、如何复习、如何沉淀”组织：概览、知识、主动回忆、计划、导入、管理。公开页与工作台共享字体、色彩、边框和状态语义，版式分别适合展示与操作。

初始 tokens 使用任务书指定暖白 `#FBFAF7`、正文 `#1F1D1A`、墨绿 `#2F7A63`；深色采用 `#141413`、正文 `#ECEBE6`、强调色 `#6CC3A5`。它们不是对主题进行 CSS invert。正文不小于 16px；频繁使用的标签与表单不小于 14px；阅读正文约 720px，表格/代码独立横向滚动。字体必须离线可用，英文优先本地 Manrope/Inter，中文使用 Noto/系统回退。

公开首页与后台不共用同一套卡片墙。首页通过大字、开放留白和编辑式分隔形成节奏；工作台以列表、三栏知识库、统计区及任务区建立密度。按钮须有真实操作，空状态给出下一步入口；统计值来自数据库，不以装饰数值替代。

## 源码给出的具体经验

1. EXIST-D 的悬停菜单在导航与面板之间保留可命中的桥接区域，并让键盘焦点也能打开面板。实现中应保留这一交互原则，否则纸边虽漂亮，菜单会在移动指针时反复关闭。
2. 同一内容在公开搜索与私有搜索中应使用不同投影。EXIST-D 在构建时剔除草稿；本系统必须进一步在 API 中实时处理模块开关与字段权限。
3. Nim 的媒体共享布局让用户知道当前弹窗来自哪个项目，但普通编辑弹窗需要优先可靠的焦点限制、Escape、取消和保存反馈。
4. Shiro 的三态主题避免把“系统主题”当作单纯的浅色值；本系统将跟随系统与管理员默认值分别保存。
5. Motion Primitives 的数值动画只负责显示目标值；目标值仍必须来自真实查询结果。本系统不以动画函数产生学习成绩。

## 其他视觉资料

[shadcn/ui button 实现](https://github.com/shadcn-ui/ui/blob/main/apps/v4/registry/new-york-v4/ui/button.tsx) 的 variant/size、焦点与 disabled 规则适合作为基础控件契约。实际读取 [Magic UI MagicCard](https://github.com/magicuidesign/magicui/blob/main/apps/www/registry/magicui/magic-card.tsx) 后，决定不把全屏发光/彩色渐变用于知识工作台，其 pointer-follow 效果只适合少数展示入口。GSAP、Siteinspire 与 Awwwards 用于比较展示节奏；本系统无复杂滚动时间轴需求，不额外引入 GSAP 或追求满屏视觉特效。

调研中补充阅读 CodeMirror `EditorState` 和 react-markdown `defaultUrlTransform` 实现，使编辑/预览的稳定性与安全性成为视觉体验的一部分，而非仅模仿外观。
