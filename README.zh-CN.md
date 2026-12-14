# everything-zero-mcp · 零常驻 Windows Everything MCP 与 DSH 插件

[English](README.md) · [简体中文](README.zh-CN.md)

让 AI Agent 拥有毫秒级全盘 NTFS 检索能力，同时平时 **0 MB 常驻内存**。

## 核心特点

1. **按需无窗唤醒**：平时无需开机自启 Everything 客户端（只需保留约 10 MB 的无 UAC 系统代理服务）；AI 发起检索时自动无窗拉起 Everything 并完成查询。
2. **所有权安全自动退出**：查询空闲默认 `90` 秒（可通过 `EVERYTHING_IDLE_EXIT_SECONDS` 配置）后自动调用 `Everything.exe -exit` 归零内存——且**仅退出由本 MCP 启动的实例**，绝不误杀你自己手动打开的 Everything 窗口。
3. **零硬编码自动探测**：自动从环境变量、`PATH`、`Program Files`、Scoop、Chocolatey、WinGet 与注册表定位 `es.exe` 和 `Everything.exe`。
4. **安全清洗**：自动过滤控制字符与异常 CLI 开关注入，严格校验盘符与扩展名。
5. **同时兼容 MCP 1.x / 2.x 与 DeepSeek Harness**：内附开箱即用的 `dsh-bundle/` 插件包，支持所有主流 MCP 客户端及 DSH `0.2.2-rc.5+`。

## 提供 6 个高频工具

- `everything_search`：全盘毫秒搜索（路径、扩展名、正则、大小写、仅文件/仅目录、按修改时间/大小/名称排序）
- `everything_find_large_files`：一键定位指定盘符或目录下的大文件
- `everything_recent_files`：快速查看最近修改的文件（支持按 `within_hours` 过滤）
- `everything_find_duplicates`：零磁盘读取聚类疑似重复文件（同名 + 同字节数），统计可回收空间
- `everything_disk_summary`：直接利用 Everything 索引汇总大文件扩展名与目录占用
- `everything_status`：查看二进制路径探测、IPC 状态与空闲退出倒计时

## 快速安装

```powershell
pip install git+https://github.com/kiive357q/everything-zero-mcp.git
```

在 Claude / Codex / Antigravity / Cursor 等 MCP 配置中加入：

```json
{
  "mcpServers": {
    "everything-zero": {
      "command": "everything-zero-mcp",
      "env": {
        "EVERYTHING_IDLE_EXIT_SECONDS": "90"
      }
    }
  }
}
```

DSH 用户可直接安装仓库内的 `dsh-bundle/` 目录：

```powershell
dsh plugin --profile desktop add ./dsh-bundle
```

## 开源协议

MIT © 2026 kiive357q
