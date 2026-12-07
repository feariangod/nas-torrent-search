# 从零开始：把已授权的 OpenList 文件只读下载到 NAS

先用本地样件走通，再换自己的云盘。全程分三步验收：**网页能看到** → **DAV 能列出** → **NAS 上的新文件已读回**。本文不需要公开 NAS 端口、复制浏览器登录态或使用生产账号测试。脚本只发 `PROPFIND` 和 `GET`。

## 1. 在 NAS 上启动独立实例

前提：有 Docker Engine（也可用 NAS 的容器管理器填写同等设置）、普通非 root 用户、Python 3.11+（本仓库统一支持基线），以及能创建硬链接的本地文件系统。以下命令在 **Docker 宿主机** 同一个 shell 执行。选一个新的私有目录及未占用的宿主端口，不要复用已有容器、数据库或生产目录。

```sh
umask 077
LAB="$HOME/openlist-dav-lab"
# 必须是新目录；已存在则停止，不覆盖样件。
mkdir -m 700 "$LAB" || exit 1
mkdir -p "$LAB/data" "$LAB/source/release/empty" "$LAB/downloads"
printf '%s\n' 'authorized DAV sample' > "$LAB/source/release/read me.txt"
# 从官方镜像选定要部署的 v4 (>4.1.0) 标签，拉取后按摘要启动。
printf 'OpenList image tag: '; read -r TAG
docker pull "openlistteam/openlist:$TAG" || exit 1
IMAGE=$(docker image inspect --format '{{index .RepoDigests 0}}' "openlistteam/openlist:$TAG") || exit 1
docker run -d --name openlist-dav-lab --user "$(id -u):$(id -g)" \
  -p 127.0.0.1:15244:5244 -e UMASK=077 \
  -v "$LAB/data:/opt/openlist/data" -v "$LAB/source:/source:ro" "$IMAGE"
```

`data` 要对容器运行 UID 可写，`source` 只读；不要挂整个 NAS、下载目标、Docker socket 或使用特权模式。私下查看首次启动的 `docker logs openlist-dav-lab` 取得初始管理员密码（不要转发日志），在 `http://127.0.0.1:15244/` 用 `admin` 登录并更换密码。若在工作站操作，可运行 `ssh -N -L 15244:127.0.0.1:15244 USER@NAS_HOST`，浏览器打开工作站的同一回环地址。数据库、配置和备份均按密钥保管；升级前停实例备份整个私有数据目录，不直接改数据库。

**地址与路径是两件事。** 宿主机和 SSH 转发使用映射端口 `15244`；另一个容器的 `127.0.0.1` 是它自己。同一自定义 Docker 网络内可按服务名访问容器端口 `5244`，但本工具拒绝向非回环地址明文发送 Basic 凭据：从容器运行时请使用证书可信的 HTTPS 入口，或在宿主机运行。远程客户端也使用 HTTPS 或回环 SSH 隧道，不需要开放 WAN/UPnP。`/source` 是容器内的文件路径，不是宿主机目录，也不是 DAV 地址。若把脚本放在另一个容器，必须把 NAS 的接收目录单独以可写卷映射给**该客户端**，否则文件只落在容器里。

## 2. 添加一种来源，建立只读用户

| 来源 | 管理员在「管理 → 存储 → 添加」操作 |
|---|---|
| 本地样件（先做这个） | 选 **Local storage / 本地存储**，挂载路径 `/sample`，根文件夹路径 `/source`。保存后在网页打开 `/sample/release`，应看到 `read me.txt` 和空目录 `empty`。 |
| 自己的 115 | 在官方客户端建一个专用接收文件夹，进入它取得目录 ID（网页 `cid`）。选 **115 Open Platform**，填写挂载路径 `/incoming115` 和该 ID，而不是整盘根。按驱动的授权向导用自己的账号同意访问；仅在自己的管理页面填所需 access/refresh token。保存后核对一份已知文件。不要把 token 当 DAV 密码。 |
| 自己的夸克 | 按安装版本和账号许可选择可用驱动。例如 **QuarkTV**：设 `/incoming-quark` 和专用文件夹 ID，保存，在存储列表用自己的官方 App 扫码确认，按驱动说明禁用再启用该条目。不同夸克驱动凭据不通用；上游提示旧接口维护有限，不保证账号一定可用。如需借用会话或第三方代登，停止，改走手动路径。 |
| 有权接收的分享／不支持的驱动 | 在提供方官方网页或 App 打开分享，确认授权、选文件或整个目录，**保存到自己的专用文件夹**，等任务完成并核对叶子文件，再从已挂载的该目录读取。分享页 URL 不是 DAV 路径。不能挂载时用官方客户端下载，人工核对后放到本地 `source`，用本地存储流程；不绕过访问、订阅或下载限制。 |

在存储项中把 **WebDAV 策略**设为 **本机代理 / native (local) proxy**（驱动提供时）；不是网页的「Web 代理」。这样 GET 的字节经 OpenList 中转，不需要把 DAV 密码交给存储商/CDN。

「管理 → 用户」新建普通用户，如 `dav-reader`，设独有密码，**基本路径**设 `/sample`（切云盘时改为目标挂载点或更窄子目录）。只启用 **WebDAV 读取**。不授予 WebDAV 管理、上传/建目录、改名、移动、复制、删除、离线下载、绕过密码或管理员权限；保持访客禁用。用该用户重新登录检查只能看到预期目录。用户眼里的 `/` 已经是 `/sample`，不要再加一次 `/sample`。本地下载写权限属于运行 Python 的 NAS 用户，与 OpenList 的远端写权限无关。

## 3. 先枚举，再落盘

在仓库根目录运行。`DAV_BASE` 是 DAV 服务根，不是 UI 的 `/#/...`、分享链接或 `/api`。下面的 `LAB` 是上面的私有 NAS 目录。远端路径输入**未编码**的人类可读名称，保留大小写并用引号包住。交互执行会隐式提示 DAV 密码；自动化可由秘密管理器短时注入 `DAV_PASSWORD`。不要把密码放入命令行、URL、仓库、日志或 shell 历史。

```sh
export DAV_BASE=http://127.0.0.1:15244/dav/ DAV_USER=dav-reader
python3 scripts/dav_transfer.py list /
python3 scripts/dav_transfer.py list --recursive /release
python3 scripts/dav_transfer.py get '/release/read me.txt' "$LAB/downloads/one.txt"
cmp "$LAB/source/release/read me.txt" "$LAB/downloads/one.txt"
# 目录目标必须不存在，父目录必须已存在且仅受可信用户控制。
python3 scripts/dav_transfer.py tree /release "$LAB/downloads/release-copy"
diff -r "$LAB/source/release" "$LAB/downloads/release-copy"
```

- `list` 每行一个 JSON 对象（类型、相对于用户根的路径、字节数）；文件大小未知为 `null`，不等于零。递归是逐目录 `Depth: 1`，不要求服务器支持无限深度。命令退出非零时不能采用已有输出作为完整清单。
- `get` 先用 `Depth: 0` 核对对象，再流式写到目标同目录私有 `.dav-*.part`。校验 DAV/GET 已知长度、写入时 SHA-256、`fsync`、关闭后重开读回，最后用硬链接原子发布同一 inode；目标已存在（含符号链接或另一个写入者抢先创建）即失败，没有覆盖回退。已知大小至少要有一个来源。不对不支持硬链接的 SMB/FAT/映射盘放宽要求，可改在 NAS 本地支持的卷运行。读回校验不是提供方签名、掉电持久性或介质健康证明。
- `tree` 保留相对路径和空目录，逐文件发布，**不是整个目录的事务，也不是远端快照**。最后一行 `complete: true`、`files`、`bytes` 且退出 0 才是遍历完成。传输时保持来源不变，和来源清单核对名称、数量、大小及独立校验和（如有）。中途失败保留此前核验过的文件，不合并、不覆盖、不自动断点续传；排除原因后使用另一个新目录。异常断电可能留下 `.part`；确认无活动进程并核对目录后人工清理。

## 故障定位

| 现象 | 检查什么 |
|---|---|
| 拒绝连接、超时、TLS 错误 | 从实际运行客户端的位置测地址和端口；核对服务名、绑定、SSH 隧道和证书链。不要关闭证书验证。若期望落 NAS 盘，先检查挂载点确实在线、权限和可用空间。 |
| 401 / 403 | 用普通用户验证 DAV 登录、WebDAV 读取和基本路径；如果只有一个存储失败，再查驱动授权或目录限制。不要改用管理员凭据规避。 |
| 404 / 405 / 返回 HTML | 检查 `/dav/`、用户相对路径、反向代理是否保留 DAV 方法和前缀。网页/API 能列出不等于 DAV 可用。`POST /api/auth/login` 和 `/api/fs/list` 属于 JSON API，由 OpenList token 授权；不要把 token 放进 DAV Basic 密码，也不要把驱动 token/cookie 发给任一客户端。 |
| 207 但漏文件／大小不符 | 207 是多状态，须检查成员及其属性状态；工具会拒绝缺少类型、越界 href 等。刷新官方客户端和 OpenList 目录；检查真实叶子文件、所有分卷和长度，不按页面标题或聚合体积验收。 |
| 301/302/307/308、CDN 403/412 | 工具不跟随**任何**重定向，也不打印 `Location`。检查规范 DAV 基址、目录末尾斜线、反向代理及存储的 DAV 本机代理策略。不要使用 `--location-trusted`，不要复制签名 URL、Authorization 或 Cookie 到下一个主机。驱动不能代理时走官方手动下载。 |
| 429 / 5xx / 某一盘空了 | 先暂停重试。分别测试 DAV 用户根、已知本地样件及问题挂载点，对照同用户网页。只有云盘失败就查提供方状态/限额和授权到期；各存储 DAV 都失败再查反向代理、服务日志、磁盘空间。日志先脱敏。不要直接编辑生产数据库。 |
| 短读、读回失败、目标存在、硬链接失败 | 不标成功。先查来源是否变更、网络截断、NAS 空间、卷类型、目标名称冲突。仅在可信且不会被他人改动的私有目录下载。用新目标重试，再核对读回摘要和官方校验清单。 |

## 不接生产服务的验收

```sh
python3 -B -m unittest discover -s tests -p test_dav_transfer.py -v
# 可选：一次性虚拟环境，为同一套测试启用真实的回环 WsgiDAV 服务。
VENV=$(mktemp -d) && python3 -m venv "$VENV" && \
  "$VENV/bin/python" -m pip install 'WsgiDAV==4.3.3' && \
  "$VENV/bin/python" -B -m unittest discover -s tests -p test_dav_transfer.py -v
```

测试使用临时目录、动态端口和临时密码，不读取 OpenList 实例或云盘凭据。WsgiDAV 验收证明 DAV 互操作，不证明某个提供方可用。演示后可执行 `docker stop openlist-dav-lab`、`docker rm openlist-dav-lab`；绑定的数据和下载目录不会随容器移除。

**上游依据**（按所安装版本核对界面）：[Docker 安装](https://doc.oplist.org/guide/installation/docker)、[本地存储](https://doc.oplist.org/guide/drivers/local)、[用户权限](https://doc.oplist.org/guide/advanced/user)、[WebDAV](https://doc.oplist.org/guide/advanced/webdav)、[存储代理策略](https://doc.oplist.org/guide/drivers/common)、[115 开放平台](https://doc.oplist.org/guide/drivers/115_open)、[夸克各驱动和限制](https://doc.oplist.org/guide/drivers/quark)。
