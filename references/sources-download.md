# 从授权目录找到镜像，再交给 qBittorrent

从仓库根目录运行。脚本只用 Python 3 标准库；下列交互命令使用 Bash、curl。没有配置 NAS 的机器也能完成前两节。不要使用私有订阅、带口令的链接、个人 Cookie 或未经授权的索引。

## 1. 搜索：选一个来源，不自动下载

```bash
python3 -B scripts/source_search.py --config examples/sources.example.json --source local 'amd64 server'
python3 -B scripts/source_search.py --config examples/sources.example.json --source ubuntu '24.04.4 live-server amd64'
python3 -B -m unittest discover -s tests -p 'test_sources.py' -v
```

`local` 只查配置里的 `items`，不会联网；快照可能过期。`ubuntu` 每次只读取 Ubuntu 官方 HTML 目录，只返回同源 `.torrent` 链接，不访问种子、ISO 或 tracker。按空白拆词，忽略大小写，标题须包含所有词。返回 JSON 数组；退出码 0 表示有匹配，1 表示无匹配，2 表示配置、网络或校验出错。多候选时先核对版本、架构和镜像类型，不自动选第一条。

自己的目录：复制 `examples/sources.example.json` 到仓库外，将 `--config` 指向副本。在 `sources` 下新增命名条目，`catalog` 填 `items`（每项 `title`、`torrent_url`），`html` 填一个公开、直接返回 HTML 的官方目录 `url`。只有确认该来源和用途获准后才设 `authorized: true`；此字段是操作者的确认，不是授权证明。仅解析页面中的静态链接，不递归、不执行 JS、不支持 RSS/Torznab 或带鉴权的源。

## 2. 只取一个 .torrent，不取 ISO

以下固定版本用于复现实测，不代表最新。先用上一节确认候选仍在官方目录；如已移除，应重新选择官方条目并重新核验，不得沿用此哈希。这里显式创建临时目录，只写元数据。

```bash
work=$(mktemp -d) || exit 1
torrent="$work/ubuntu-server.torrent"
expected=62a4d9e139f3315f8716bcccca0cc984a9809da1
curl -q --fail --silent --show-error --proto '=https' --noproxy '*' --max-time 30 --max-filesize 16777216 \
  -o "$torrent" 'https://releases.ubuntu.com/24.04/ubuntu-24.04.4-live-server-amd64.iso.torrent' &&
python3 -B scripts/qb_client.py add "$torrent" --expect "$expected" &&
python3 -B scripts/torrent_verify_local.py "$torrent" --expect "$expected"
```

`offline_preview` 是对**原始 info 字节**计算的 v1 SHA-1，不登录、不写队列。只接受规范编码且含 v1 `pieces` 的小型种子，不接受磁力链接、纯 v2、HTML 登录页。哈希钉住的是这份元数据，不是镜像的 SHA-256，也不是发行方签名。

## 3. 连接你授权管理的独立 qBittorrent

在客户端的「设置 → Web UI」中启用身份验证，关闭本机/白名单免认证；保留 CSRF、Host 校验，关闭自动端口映射。为测试设置单独的保存目录与磁盘配额，检查该实例的下载、上传及完成后动作。不要把管理端口映射到公网。qBittorrent 登录态有管理权限，环境变量不是权限隔离；优先用专用实例和专用系统账号。

推荐 WebUI 开启 HTTPS，或由受信任反向代理终止 TLS；证书必须与主机名匹配。私有 CA 可用 `SSL_CERT_FILE` 指向已核实来源的 PEM 信任包。不要关闭证书校验。下面的函数只向 qBittorrent 客户端进程传递凭据，不把密码放进命令行、历史或配置；在未启用 `set -x` 的 Bash 中执行。**不要 export 下面的临时变量，也不要把这段放进日志。**

```bash
set +x
read -r -p '授权 WebUI 基址（HTTPS，可含反代前缀，不含 /api/v2）：' base
read -r -p 'WebUI 用户名：' qb_user
read -rs -p 'WebUI 密码：' qb_pass; printf '\n'
qb_flags=()
qb() { NAS_QB_URL="$base" NAS_QB_USERNAME="$qb_user" NAS_QB_PASSWORD="$qb_pass" \
  python3 -B scripts/qb_client.py "${qb_flags[@]}" "$@"; }
qb check
```

**只有同机数字回环地址才允许显式明文。** 例如 WebUI 已绑定 `127.0.0.1:8080` 时，在同一个 Bash 里执行：

```bash
base=http://127.0.0.1:8080
qb_flags=(--allow-loopback-http)
qb check
```

IPv6 写 `http://[::1]:8080`。`localhost`、LAN IP、容器名、通配地址不能借这个开关使用 HTTP。容器内的回环指容器自身，不是宿主机。即使本机也要认证；不信任本机其他进程时请用 HTTPS。脚本直连，不用环境代理；拒绝重定向、URL 中的认证、查询串及片段。不要把凭据交给搜索源；也不要在 CI 输出完整环境。会话 Cookie 只在内存中按服务器返回的名字使用，旧版 `200 Ok.` 和新版 `204` 都要再读 `app/version` 才确认登录。

## 4. 队列写入与开始传输是两个决定

在上述变量仍有效的同一 Bash 中操作。先确认 WebUI 指向的是目标实例。`check`/`status` 会创建登录会话，但不改任务。`status` 只查指定的完整哈希，不列出其他任务。

```bash
qb status "$expected"   # 未找到：not_found，退出 1
# 选择 A：只添加为停止状态，并回读确认；不会主动启动传输
qb add "$torrent" --expect "$expected" --apply
qb status "$expected"
```

**选择 B（替代 A，不要顺序执行）**：确认获准下载和上传、出口允许 P2P、磁盘够用，并接受对等节点可看到出口 IP 后，才可运行：

```bash
qb add "$torrent" --expect "$expected" --apply --start
qb status "$expected"
```

重复添加返回 `already_present_unchanged`，不会改动已有任务。如已选 A，需要开始时请在 WebUI 核对哈希后手动启动。`present_after_add` 表示按完整哈希回读到了任务，而非下载成功。超时、连接中断或状态不符时先 `status` 复查，不自动重发。403 检查登录限制及反代 Origin/Host；TLS 错误检查 CA、证书名、系统时间，不降级。完成后在 WebUI 按授权策略停止做种，核查实际文件，清除 shell 变量与自己创建的元数据临时文件：

```bash
unset -f qb; unset qb_user qb_pass base qb_flags
rm -- "$torrent" && rmdir -- "$work"
```

## 5. 实测证据与边界

- 官方目录实测：查到 `ubuntu-24.04.4-live-server-amd64.iso.torrent`；HTTPS 返回 200，元数据 260182 字节；其中镜像大小 3405469696 字节，v1 哈希见上。未取 ISO、未连 tracker、未将官方种子加入队列。
- 独立 qBittorrent-nox 4.5.2 实测：临时配置、隔离套接字，用无 tracker 的临时自制种子完成登录、版本检查、停止添加、按哈希回读；实际状态 `pausedDL`，`downloaded=0`。未连接 NAS。5.2 登录分支通过隔离 HTTP 测试，不是实机 5.2 验收。
- `.torrent` 经 HTTPS 获取只是元数据。Web seed 是用 HTTP(S) 服务端提供**内容字节**；P2P 是从对等节点收发分片。客户端可能混用二者，`progress=1`、存在 tracker、连接数大于零都不能单独证明有 P2P 字节传输或做种。要声称 P2P 成功，需要独立的对等传输证据；要验收镜像，另用发行方可信签名密钥验证对应版本清单，再比对实际 ISO 的摘要。本次不声称两者通过。

接口依据：[qBittorrent 官方 WebUI API](https://github.com/qbittorrent/qBittorrent/wiki/WebUI-API-%28qBittorrent-5.0%29)；[Ubuntu 官方目录](https://releases.ubuntu.com/24.04/)。
