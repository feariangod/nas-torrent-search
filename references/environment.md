# 新机器配置清单

先画出你的两条路线：`授权索引 → qBittorrent 下载目录 → NAS 媒体库`；或 `本人网盘 → OpenList 挂载 → WebDAV 读取 → NAS 媒体库`。二选一就能开始，不要求公网端口，不依赖作者的网盘或账号。

| 在哪里 | 准备什么 | 自检 |
|---|---|---|
| Hermes 实际运行命令的主机/容器 | Python 3.11+、项目完整目录；终端工具已启用。可选 ffmpeg/ffprobe、GnuPG、sha512sum | `python3 scripts/quickstart.py`；需要音画探测再运行 `ffprobe -version` |
| 来源和下载器 | 授权目录/RSS/索引、独立的下载工作目录、qBittorrent Web UI 的服务地址和认证 | [来源和下载器手册](sources-download.md)；先只搜索、读状态 |
| 存储服务 | 自己管理的 OpenList 实例、自己授权的驱动账号、只读 DAV 用户 | [DAV 手册](openlist-dav.md)；先核目录再核已知小文件 |
| NAS 目标 | 安装者创建一个专用临时落点和一个独立媒体目录；给 Hermes 运行用户写权限，播放器只读 | `id`、`df -h`、`test -w "$NAS_LIBRARY"`；最后用播放器身份打开小文件 |
| 媒体库/播放器 | 在 Jellyfin、Emby 或自己的电视播放器里把最终目录添加为媒体库或网络共享 | 先手动扫描；在目标设备打开文件、切音轨及字幕、拖动播放位置 |

## 主机路径、容器路径和权限

例如，宿主机准备 `~/nas-demo/downloads`、`~/nas-demo/library`。下载器容器可以把前者读写挂成 `/downloads`；Hermes 容器把同一宿主目录挂成 `/incoming`（只读），后者挂成 `/library`（读写）；媒体库容器把后者挂成 `/media`（只读）。因此下载器显示的 `/downloads/a.mkv` **不一定是 Hermes 的路径**。各容器中分别验证对应文件的字节数。容器内的 `127.0.0.1` 只指自己；跨主机或容器走用户配置的服务名/HTTPS，绝不为跑通示例关闭认证。

只要文件已在本地（包括绿联等厂商客户端已下载的文件），就可以单独用安全归档入口。以下命令从仓库根目录执行，目标为本次测试创建的私有目录：

```sh
NAS_LIBRARY="$(mktemp -d)"
DIGEST=1fc9ca4d1d95d7b96e5691931c109179b648f43a73fabf9eaa3b83974cc3075a
python3 scripts/library_file.py fixtures/sample.txt "$NAS_LIBRARY" --sha256 "$DIGEST"
python3 scripts/library_file.py fixtures/sample.txt "$NAS_LIBRARY" --sha256 "$DIGEST" --apply
python3 scripts/library_file.py fixtures/sample.txt "$NAS_LIBRARY" --sha256 "$DIGEST" --apply
```

依次是计划、完成并读回、相同文件跳过。正式使用要换成可信清单中的摘要；自算源摘要只验证复制一致，不代表发行者身份。只指向可信且不由其他用户并发修改的目录；符号链接不可作目标目录，同名不同内容会拒绝。这条本地归档路径需要 POSIX 硬链接，不支持时会安全失败。新文件默认私有；服务需要读时，由管理员只对验收完成的目录/文件设置指定媒体组的读取权限或 ACL，检查目标客户端能读取。不要把整个共享目录递归改成可写。

## 可选环节与不能自动替你的事

- **网盘分享/离线保存**：在服务商官方界面登录自己的账号；只接受自己有权访问的分享、核对叶子文件与大小后保存至专用目录。待 OpenList 能列出新文件后接 DAV 路线。云端保存不是落盘；不提取浏览器 Cookie、不复用作者会话。厂商 NAS 客户端是另一条路线，得到本地文件后接上面的归档步骤。
- **质量取舍**：先确认作品、年份、剪辑、季集、来源与语言需求，再比较真实文件树和视听流；不要仅按体积、搜索排名或可秒传排序。候选证据不足时保留两个并列选项，不误报收藏版。字幕、游戏验证见 [验收手册](media-delivery.md)。
- **订阅**：需要定期关注时，用你自己的来源和下载器配置 RSS 规则，先仅预览匹配；检查错误命中、下载目录、磁盘配额后再选择是否启用自动提交。本 skill 不安装常驻任务，不内置任何订阅。
- **字幕时间轴**：先用 `python3 scripts/score_subtitle_candidates.py VIDEO CANDIDATE_DIR` 对比候选末句与片长；已有同版可信参考字幕时，用 `python3 scripts/subtitle_offset_compare.py REFERENCE.srt CANDIDATE.ass` 看前中后三段偏移。最近时间点相近并不证明是同一句，更不证明同屏双语。内封文本轨可在用户确认轨号后用 `ffmpeg -n -i VIDEO -map 0:s:0 REFERENCE.srt` 提取到空的工作目录；图形字幕不能当文本提取。手动抽听前中后对应台词再报告同步。
- **电视端**：设置只读媒体共享或自己管理的媒体库服务，播放器中添加自己的源。不要把 DAV 管理账号交给电视。能在目录里看见标题不等于能播，特别是双字幕、HDR 或无损音频，要实际切换验证。TVBox 和厂商专用部署不随此包自动安装。
- **消息投递**：启用者在目标 Hermes 配置档运行 `hermes gateway setup`，选自己的消息平台并在本机授权；确认接收人后先发一条无敏感内容的测试消息。日常默认只回复当前会话。通知只发验收摘要、失败项和时间，不放带签名下载 URL、凭据或 NAS 内网信息。飞书独立文件上传、跨 Agent 派单不是此包默认开启的服务。
- **排错顺序**：先看来源是否给出正确叶子文件，再看下载器/驱动是否取得内容，然后检查容器映射与可用空间，最后检查播放器账号权限和媒体库扫描。在哪一步缺证据就停在哪一步；不要重装全部服务。
