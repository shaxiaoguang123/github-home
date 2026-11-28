# 浏览器环境与验收路径

记录日期：2026-11-28（Asia/Shanghai）。本文保留实际环境阻塞及解除过程；最新功能结论见交付与浏览器报告。

1. `/usr/bin/chromium` 只有包装脚本，没有对应的浏览器实体。最初14个Playwright场景在启动浏览器时停止，未进入应用，不能算作功能通过。
2. 官方 `playwright install chromium` 下载在本执行环境返回HTTP403。托管浏览器一度打开真实开发服务，发现并修复Radix Slot子元素异常及深色按钮对比度；随后该托管浏览器出现Aw Snap error9及CDP调用超时。
3. 扩大可执行文件检查后找到已有的 `/tmp/chromium`（Chromium158.0.8127.0）。普通用户、`--no-sandbox`、两个独立Cookie上下文、交互和截图均实际工作。系统FFmpeg7.1.5支持本地录屏。基于该浏览器开始逐项真实应用验收；这推翻了早期“无其他本地浏览器”的判断。
4. GitHub Actions成功从官方渠道安装与Playwright1.65.1匹配的浏览器。临时工作流将运行时作为一天期artifact导出，通过GitHub连接器下载；本地执行 `chrome-headless-shell --version` 返回 **Google Chrome for Testing159.0.8154.6**。之后完整回归使用这份官方运行时与配套FFmpeg；临时导出步骤已从最终工作流移除。

独立执行单元不共享localhost网络空间。因此服务、健康检查和Playwright必须在同一进程树中运行。默认Playwright `webServer`配置已满足此要求；并行审查使用各自的测试数据目录和端口，没有读取个人数据库。

所有测试浏览器、原始Trace与录像都属于执行环境，不作为应用依赖或仓库内容。普通用户按README安装Playwright浏览器即可复现。CI与本地结果分别报告，不把环境探针当作应用验证。
