# 依赖清单：按要用的功能安装

**最小环境：Python 3.11+、Linux/macOS/WSL 的 POSIX 文件系统，以及可写、支持硬链接的临时目录。** 解压 ZIP 后即可运行 `python3 scripts/quickstart.py`。所有 `scripts/` 下的 Python 工具只使用标准库或同仓库模块，不需要先跑 `pip install`。Git、Hermes、Docker、网盘账号和下载器都不是离线演练的前提。以下从仓库根目录运行；在容器中使用 Hermes 时，请在**实际执行脚本的容器**检查工具。

| 我要做什么 | 需要什么、装在哪 | 最小自检 |
|---|---|---|
| 跑离线样件或核对 `.torrent` | 客户端 Python 3.11+；样件随仓库附带 | `python3 --version`；`python3 scripts/quickstart.py` |
| 用 Hermes 调用 | 已配置好的 Hermes Agent，启用技能及终端工具，安装**完整**项目目录；从源码克隆、比对版本需要 Git，README 的 Git 安装例还需 `tar` | `hermes skills list`；确认能看到 `nas-torrent-search` |
| 检索来源 | 本地 JSON 清单不需联网；官方静态 HTML 目录需 DNS、HTTPS 出口和可信 CA。手册里获取 `.torrent` 的示例用 Bash 和 `curl` | `python3 scripts/source_search.py --config examples/sources.example.json --source local 'amd64 server'`；见[来源配置](sources-download.md) |
| 提交与跟踪 BT 任务 | 下载端运行 qBittorrent（可用 `qbittorrent-nox`），启用带认证的 Web UI；客户端能访问它，并提供自己的服务地址、账号。仅预览种子可不装下载器。实际下载还需要目标空间及允许 P2P 的网络 | 按[下载器手册](sources-download.md)运行 `qb check`；它是手册定义的 Bash 函数，不是要安装的程序 |
| 从网盘经 DAV 复制到 NAS | 服务端已有 OpenList 或兼容 WebDAV 服务、已授权的存储驱动及只读 DAV 用户；仅按容器教程自建 OpenList 时需要 Docker。客户端需可写目标目录、足够空间、硬链接支持；列目录不需要目标写权限 | 设置 `DAV_BASE`、`DAV_USER` 后运行 `python3 scripts/dav_transfer.py list /`；[配置与读回测试](openlist-dav.md) |
| 本地归档、查重 | 来源可读，目标目录由当前用户控制，目标文件系统支持硬链接。媒体库服务不是必需 | `python3 scripts/quickstart.py`；部署时对真正的目标目录另做一次[小文件测试](environment.md) |
| 检查视频、音轨、字幕 | 在脚本运行端安装 FFmpeg 工具集。读容器和媒体流、按片长筛字幕要 `ffprobe`；提取内封文本字幕、生成测试视频要 `ffmpeg`。仅比对两份已有 SRT/ASS 时间轴或核对游戏分卷摘要不需要它们 | `ffprobe -version`；`ffmpeg -version`；[媒体验收](media-delivery.md) |
| 验证官方 Linux 镜像 | GnuPG (`gpg`)、可信发行方签名密钥、对应版本签名和清单；Linux 示例用 `sha512sum`，macOS 可用 `shasum -a 512` 计算 ISO 的 SHA-512 | `gpg --version`；对照[签名与镜像验收步骤](linux-validation.md)，不能只对比一个哈希 |
| 比较安装副本或运行全部开发测试 | 对照工具需要 Git 工作副本和 Python 3.11+；完整测试另需 Git、FFmpeg 工具集、可用本地回环端口，以及下列可选测试包。独立播放器、真实云盘或生产 qBittorrent 均非测试前提 | `python3 -m unittest discover -s tests -v`；留意 `skipped`，不是全部通过 |

## 可选：复现本地 DAV 服务集成测试

仅开发或验收时需要 `WsgiDAV==4.3.3`（复现实测版本，**不是生产服务版本要求**）。不需要 pytest，也不要往 NAS 的 Hermes 运行环境全局安装。Git 工作副本或解压目录下执行：

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-test-dav.txt
.venv/bin/python -m unittest discover -s tests -p 'test_dav_transfer.py' -v
```

缺少 `venv`/`ensurepip` 时安装操作系统与当前 Python 对应的 venv 组件；缺少 FFmpeg 时从系统包管理器安装 `ffmpeg`，然后确认 **两个**可执行文件都在终端的 `PATH` 中。不要用名叫 `ffmpeg` 的 Python 包代替系统命令。

**不需要安装** `requests`、`libtorrent`、OpenList MCP 或数据库服务来运行本仓库的 Python 脚本；Jellyfin/Emby、电视播放器和消息网关仅用于各自的最终验收或通知。真实凭据仅在自己的环境配置，不写入仓库。