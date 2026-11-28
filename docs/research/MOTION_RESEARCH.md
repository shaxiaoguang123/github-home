# 动效实现调研

实际阅读日期：2026-11-28。下面列出源码机制与本项目采用的原则，最终实现参数和验收记录分别见 `MOTION.md` 与 `docs/testing/INTERACTION_REVIEW.md`。

## 阅读清单

| 源文件 | 实际机制 | 采用决策 |
| --- | --- | --- |
| [EXIST-D home.css](https://github.com/EXIST-D/exist-d.github.io/blob/1350825a59f29c6fe0d130a2841e3d37c1ac49b7/src/styles/home.css) | 字符从轻微 Y 位移进入；文字到位后高亮从左至右 `scaleX`；社交入口小幅上移；媒体 hover 旋转 | 标题只播放短暂入场，标记与 SVG 下划线建立次序；不让每次读题重播首屏动画 |
| [EXIST-D header.css](https://github.com/EXIST-D/exist-d.github.io/blob/1350825a59f29c6fe0d130a2841e3d37c1ac49b7/src/styles/header.css) | SVG stroke-dashoffset 绘线；菜单 opacity/transform；可命中的 hover bridge；`:focus-within` | 原创路径实现下划线；面板可用点击/键盘；退场要取消指针命中，避免透明遮挡 |
| [Nim app/page.tsx](https://github.com/ibelick/nim/blob/f797dc5f2689a5e28bd9d6d93b767e9fbbd10bec/app/page.tsx) | section stagger 0.15s；内容过渡约 0.3s；视频使用共享布局 Dialog；磁吸链接 | 页面有轻微层次；后台减少延迟，不让用户等完整序列再操作 |
| [TextEffect](https://github.com/ibelick/motion-primitives/blob/120f64f6ca60348e251f929e9c81f11ccbe45eda/components/core/text-effect.tsx) | char/word/line 分段；默认 stagger 0.03/0.05/0.1s；可组合 variants | 中文按字但给可访问的整句名称；较长标题缩小累计延迟；低动态模式一次显示全文 |
| [AnimatedBackground](https://github.com/ibelick/motion-primitives/blob/120f64f6ca60348e251f929e9c81f11ccbe45eda/components/core/animated-background.tsx) | unique id + `layoutId` 跟随激活项；AnimatePresence 控制进入/退出 | 用于导航和标签页状态，不用颜色作为唯一提示 |
| [MorphingDialog](https://github.com/ibelick/motion-primitives/blob/120f64f6ca60348e251f929e9c81f11ccbe45eda/components/core/morphing-dialog.tsx) | Context 保存开关；trigger/content 共享 layoutId；portal；焦点循环、Escape、事件清理 | 共享布局需保留原始触发按钮；关闭后归还焦点；保存中的对话框不能因快速点击重复提交 |
| [Magnetic](https://github.com/ibelick/motion-primitives/blob/120f64f6ca60348e251f929e9c81f11ccbe45eda/components/core/magnetic.tsx) | 指针到元素中心距离计算；MotionValue + spring；移出回零；Effect 清理监听器 | 展示入口轻微磁吸；禁用于频繁点击的评分按钮、表单与移动触屏 |
| [AnimatedNumber](https://github.com/ibelick/motion-primitives/blob/120f64f6ca60348e251f929e9c81f11ccbe45eda/components/core/animated-number.tsx) | 数值 spring + transform 格式化，目标变化时更新 spring | 只对真实后端指标作显示插值；初始为空值时显示加载状态而非虚构数字 |
| [ScrollProgress](https://github.com/ibelick/motion-primitives/blob/120f64f6ca60348e251f929e9c81f11ccbe45eda/components/core/scroll-progress.tsx) | useScroll + useSpring，左侧为 transform origin | 阅读页使用连续进度；尊重容器、路由销毁和 reduced-motion |
| [MotionConfig](https://github.com/motiondivision/motion/blob/main/packages/framer-motion/src/components/MotionConfig/index.tsx) | 继承父级配置、合并 transition；提供统一上下文 | 动效风格全局集中，避免每个页面任意设置弹簧与速度 |
| [AnimatedTabs 示例](https://github.com/ibelick/motion-primitives/blob/120f64f6ca60348e251f929e9c81f11ccbe45eda/app/docs/animated-background/animated-tabs.tsx) | 稳定 data-id 驱动共享背景；spring bounce 0.2 / duration 0.3；按钮始终保留点击目标 | 动画跟随实际选中项；在自己的 Tabs 中另补 tablist/aria-selected 与键盘交互，不把动效示例视作完整无障碍契约 |
| [Tooltip](https://github.com/ibelick/motion-primitives/blob/120f64f6ca60348e251f929e9c81f11ccbe45eda/components/ui/tooltip.tsx) | Radix Portal/Trigger/Content 处理浮层；CSS fade、95% zoom、按 side 小幅 slide；受 state 控制进入退出 | Tooltip 只解释功能，不能承载唯一操作入口；图标按钮本身必须有可访问名称，减少动态模式关闭位移 |

## 状态原则

动画表达“对象去了哪里、操作是否完成、状态如何变化”。数据写入不等待动画结束；提交成功之后才显示完成反馈。列表采用稳定业务 ID；拒绝 index 充当动态内容身份。对连续点击进行幂等处理，退场动画不能持有已失效的页面事件。

主动回忆先保留用户作答，再展开标准答案；评分更新复习日程后切题。热力图按真实日期/事件显示；任务完成反馈只在真正写入成功时触发。OCR 进度来自 worker 按页 checkpoint，不采用计时器伪造百分比。

## 减少动态效果与兼容

依据 [Motion 官方无障碍说明](https://motion.dev/docs/react-accessibility)，系统 reduced-motion 优先于管理员增强模式。大幅 transform、视差、持续运动关闭，必要反馈改为短暂 opacity 或直接切换。主题 View Transitions 属于渐进增强，不支持时以普通主题更新工作。普通笔记本性能必须通过本项目实际浏览器过程测量，不能由组件库的宣传推断。

## 必须执行的过程审查

首屏入场与手绘标记、菜单快速进入/退出、页面切换时关闭弹窗、侧栏折叠、深浅主题切换、连续评分、答案展开、看板排序、动态数字与图表、系统低动态模式。静态截图只说明最终画面，过程需 Trace/视频/连续关键帧，报告不得将源码阅读记成浏览器通过。
