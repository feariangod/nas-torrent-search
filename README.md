# NAS Torrent Search · Hermes 公开工作流

让 Hermes 从你有权访问的来源选资源，经自己的下载器或网盘取回文件，落到自己的 NAS，并说明哪些内容**真的验过**。它不提供账号、私有索引或现成媒体库。

## 第一次使用：不用 NAS，也不用填密码

**最低要求：Python 3.11+，不需要任何第三方 Python 包。** 从 ZIP 解压后跑离线演练不需要 Git、Docker、NAS 或网盘账号。下载器、DAV、FFmpeg、验签及测试各自需要什么，见 **[按功能查看依赖、安装位置与自检命令](references/dependencies.md)**。

在 Linux、macOS 或 WSL 上，从**本版本**仓库根目录运行：

```sh
python3 --version
python3 scripts/quickstart.py
```

成功时依次看到 `MATCH / MISMATCH` 和 `planned → landed_verified → already_verified`。这不是打印示例：它用随包种子做正反例，把 32 字节的文件复制到临时目录，核算目标 SHA-256，再试一次确认不会重复写。它不连接任何服务。

**装进 Hermes**：把整个项目目录（不是单独一个 `SKILL.md`）放进当前配置档的 `skills/media/nas-torrent-search/`。例如在已验证的工作副本根目录，用下面的命令复制受版本管理的内容；已有同名 skill 时命令会停下，不覆盖你的版本：

```sh
( set -eu; dest="${HERMES_HOME:-$HOME/.hermes}/skills/media/nas-torrent-search"; mkdir -p "$(dirname "$dest")"; mkdir "$dest"; git archive --format=tar HEAD -o "$dest/.install.tar"; tar -xf "$dest/.install.tar" -C "$dest"; rm "$dest/.install.tar" )
hermes skills list
```

如果从发布 ZIP 安装，先解压，手动把包含 `SKILL.md` 的那一层复制到上述**空目录**。在使用这个配置档的 Hermes 新会话里输入 `/skill nas-torrent-search`，然后说：**「先跑离线演练，再告诉我接入自己的来源和 NAS 缺哪些配置；不要添加下载。」** 用容器或 SSH 后端时，请在实际执行脚本的环境验证路径和依赖。

## 把演示换成你的环境

不要求把所有服务装一遍。**有种子**走下载器；**文件已经在自己的网盘**走 DAV；**文件已经在本地**直接看第 3 步。

| 步骤 | 入口 | 做完的判断标准 |
|---|---|---|
| 1. 添加授权来源、搜索、核对版本；需要时交给 qBittorrent | [来源与下载器配置](references/sources-download.md) | 选中的是正确的文件；有任务状态，不把提交任务当完成 |
| 2. 配置 OpenList、挂上自己的网盘、开只读 DAV、复制到 NAS | [OpenList 与 WebDAV](references/openlist-dav.md) | 测试用户能列出指定目录、取得测试文件；目标端实际读回 |
| 3. 本地文件查重、校验和归档 | `python3 scripts/library_file.py --help`；[目录与权限](references/environment.md) | 目标相同则跳过，不同则不覆盖；不自动放宽整库权限 |
| 4. 检查剧集、音轨、字幕、版本与交付状态 | [媒体验收与报告](references/media-delivery.md) | 逐项区分文件证据、人工试播与未验证项 |
| 5. 接媒体库、电视端、通知或订阅 | [环境与最后一公里](references/environment.md) | 扫库可见、目标播放器读得出、通知投递分别确认 |
| 官方 Linux 镜像实例 | [签名清单验收](references/linux-validation.md) | 验证清单签名及镜像摘要；不把 HTTPS 下载报作 P2P |

[本地包与 GitHub 的能力差异、打包与验收标准](references/parity.md)。

同版安装核对：在 Git 工作副本运行 `python3 scripts/compare_install.py /path/to/installed/nas-torrent-search --ref HEAD`。退出 0 表示跟指定提交的文件内容、路径和 Git 可执行标记一致；1 会列出缺失、不同和多余项。忽略根目录 `.git` 和 Python 字节码缓存目录，不读取额外文件的内容。此检查不代表外部账号或服务已经联通。

每条链路单独自检，某个账号失效不会阻止其他模块使用。所有示例从项目根目录运行。真实凭据留在用户机器上，不要贴进聊天、提交到 Git 或附到问题报告。开发验证：`python3 -m unittest discover -s tests -v`。
