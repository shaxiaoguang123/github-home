# Motion system

## Tokens and semantics

Shared implementation: `frontend/src/components/motion/index.tsx`.

| Token | Value | Purpose |
|---|---|---|
| fast | 160ms | hover/pressed states |
| normal | 250ms | component transitions and numeric updates |
| slow | 550ms | editorial reveal |
| easing | cubic-bezier(.22,1,.36,1) | smooth ease-out |
| spring | stiffness 330 / damping 30 | layout and dialogs |

Public title characters reveal through clipping with stagger and appear immediately with reduced motion. The landing page provides three stable links into the learning workflows. The editorial menu uses a paper edge and sequenced categories. Shared navigation indicators and layout animation keep selection continuity visible. Workspace animation should confirm state changes without holding up input.

## Engineering rules

Prefer transform and opacity for entrance and gesture animation. Use Motion layout/AnimatePresence for meaningful component transitions and CSS for hover. Do not use timers as business-state ownership. Network mutation success must update state regardless of animation. Stop pointer listeners, observers and subscriptions on unmount. Repeated clicks must not accumulate duplicate dialogs or writes.

Magnetic behavior is subtle and mouse-only. Touch targets retain their original layout and reachability. Drag feedback has keyboard alternatives. Markdown editing and repeated answer ratings must remain immediately responsive.

The site supports standard, enhanced and low motion. Operating-system reduced motion always takes priority. Low/reduced mode removes spatial travel and stagger; it still shows clear state changes. Theme selection is applied before rendering to prevent a light flash on a dark preference.

## Review protocol

Static screenshots verify resulting states. Playwright traces/video or consecutive frames verify actual transitions: title stagger, SVG line, paper menu, fast reopen, navigation, sidebar, theme, dialogs, tabs, search, task reordering, answer reveal, next question and feedback. Repeat interactions rapidly, leave during animation and run reduced-motion mode. Record only actually observed outcomes in docs/testing/INTERACTION_REVIEW.md.

## 2026-12 产品体验升级：焦点、反馈与减少动效

以下补充对应 [main.tsx](frontend/src/main.tsx)、[共享 Modal/Toasts](frontend/src/components/ui/index.tsx)、[动效组件](frontend/src/components/motion/index.tsx) 和 [styles.css](frontend/src/styles.css) 的当前实现，不新增动效框架或业务计时器。

### 焦点跟随用户任务

共享 Modal 在 `open` 从 false 变为 true、子输入的原生 `autoFocus` 挂载之前记录触发控件。不能等 `onOpenAutoFocus` 再读取 `document.activeElement`：此时焦点可能已经进入输入框，关闭时就无法回到真实入口。打开后优先聚焦第一个非隐藏 input、textarea 或 contenteditable，仍使用 Radix 的焦点约束和 Escape 处理。

关闭时，触发控件必须仍连接在文档中；焦点仍在弹窗内部或 BODY 才显式恢复，并使用 `preventScroll` 避免页面跳动。若用户已移动到另一个有效控件，不强行抢回焦点。交互通知位于另一层 portal；关闭 `.toast-container` 中的通知不能同时触发 Modal 的外部关闭，因此 `onInteractOutside` 对这些操作执行 `preventDefault`。

题目更多动作、文件动作、可选专注关联及导入执行记录使用原生 `details/summary`。展开不增加等待网络或播放动画的前置条件；收起只改变展示层级，不能丢弃输入、任务状态或恢复入口。

### 实际时长与 reduced-motion 边界

根 `MotionConfig` 的默认 transition 是标准模式 0.2s、增强模式 0.3s；既有 token 的 fast/normal/slow 仍为 0.16/0.25/0.55s。Modal 局部 transition 明确为 0.18s，标准状态的进入值为 opacity 0、y 16、scale .98，退出为 opacity 0、y 8、scale .98。数据保存、错误反馈和焦点恢复不等待这些视觉过渡。

低动效设置将 `MotionConfig.reducedMotion` 设为 `always`，其他模式为 `user`，尊重操作系统减少动效偏好。Reveal、TextReveal、Magnetic、AnimatedNumber 还显式读取低动效/系统偏好：关闭空间入场、字符延迟、鼠标磁吸和数字位移。Motion 可保留轻量 opacity 反馈；不能把 reduced-motion 描述成所有 JS 动画绝对零时长。

CSS 在系统 `prefers-reduced-motion: reduce` 下将 animation-duration 设为 .01ms、iteration-count 为 1、transition-duration 为 0，并取消平滑滚动；`html[data-motion="low"]` 同样取消 CSS 动画重复和 transition。新增规则继续沿用这些入口，不能只在某个页面私设一套“低动效”状态。

### 连续操作和通知

Toast 的成功反馈使用 `role=status`，错误使用 `role=alert`；原有存储在 4500ms 后移除，也可手动关闭。手机只呈现最新成功消息、保留所有错误，避免上传→保存→授权→发布形成多层遮挡。关闭通知只改变通知，不关闭编辑流程；通知主体不捕获指针，44px 关闭按钮可单独操作。

本轮真实浏览器已在标准动效与 reduced-motion 下分别连续开关新建文档 Modal 5 次，并验证 Escape 后原入口恢复焦点；也实际复验了发布中关闭通知后对话框仍保持打开。该结果只证明这些已执行交互，不扩展为全站每个动效均已检查。逐轮失败、修复和截图见 [产品设计验证记录](docs/testing/PRODUCT_REFINEMENT_DESIGN.md)，最终固定提交质量门见主验收报告。
