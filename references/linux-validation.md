# Linux 云电脑验收
把副本复制到目标 Hermes 配置档的 skills/media/nas-torrent-search 目录（若已存在同名技能，使用独立测试配置档，不覆盖）。从技能列表打开 nas-torrent-search，确认能打开本相对路径参考文件。以下命令从副本根目录运行，下载请另用空目录。

离线核验只用 Python 3 标准库，不需 pip 或 libtorrent。解释器占位为 python3，如使用虚拟环境则换成环境内解释器：

    python3 scripts/torrent_verify_local.py fixtures/sample.torrent --expect 99d459c13136aaa51e1a8f4768fd77b48c14ab92

预期 sample.txt、32 字节、单文件、MATCH，退出码 0。此 v1 单片样件由公开示例文本生成，无 tracker、私有数据或运行配置；不应把它加入下载队列。解析器仅用于小型、可信、规范编码的 v1 元数据；info-hash 不是 ISO 的 SHA-256。

联网测试仅在目标云电脑进行。准备浏览器、一款获准使用的 BT 客户端（如 Transmission）、GnuPG 与 sha512sum。先确认服务商允许 P2P 并有足够磁盘和流量；P2P 会向对等节点显示出口地址，并可上传分片。不修改系统路由、不开公网管理端口，关闭自动端口映射。HTTP 代理不代表 BT 对等流量也经代理；若出口不允许 P2P，不作绕行，报告网络阻塞。

1. 打开 Debian 官方 https://www.debian.org/CD/torrent-cd/ ，在 stable CD/USB 选 amd64，再找标准 netinst.iso.torrent（非教育、非 DVD）。获取这一个 .torrent，在本地运行上述解析器（换成实际文件，去掉样件 --expect），核对镜像名和大小。
2. 在 BT 客户端打开已核对的种子，选择独立的测试目录；完成后停止该任务。记录客户端状态和实际 ISO 字节数。
3. 按 https://www.debian.org/CD/verify 从对应版本与架构的 iso-cd 目录取 SHA512SUMS 和 SHA512SUMS.sign。以可信 Debian CD 签名密钥验证清单签名，再运行 sha512sum 对实际 ISO 计算摘要，与清单中完全相同文件名的条目逐字比较。签名或摘要失败则不接受；不得把找到种子、连接到 peer 或客户端显示 100% 当作发行方验证。

在本次导出中，账号、Cookie、密钥、浏览器资料、订阅地址、私网入口、绝对路径、私人样例、备份及运行时缓存均不随包。目标参数仅用相对路径与通用工具名。未携带 NAS 专用网盘、影视部署、消息投递或媒体库脚本。此副本可以提交公开前审阅，不表示获准发布。未创建仓库或发布。

实测范围（2026-12-03，云端验收）：已通过 Debian 官方 HTTPS web seed 获取 ISO，验证了发行方 SHA512SUMS 的签名，并核对了 ISO 的 SHA-512。没有使用 BT 对等节点，P2P 下载与做种均未验证。
