---
name: nas-torrent-search
description: Find an authorized public Linux image and verify its torrent metadata and downloaded contents.
version: "1.2.2"
---
# 公开种子检索与验收（1.2.2 脱敏验证子集）
只处理有权获取的内容。本副本保留原版离线核验器的解析逻辑，重写入口及参考文档。无需 NAS、网盘或媒体库；不包含原版全部集成。
1. 先按 references/linux-validation.md 安装并运行离线样件，核对名称、字节数和 info-hash。正确预期应 MATCH；把预期改成无效值应拒绝匹配。离线通过只证明核验器工作。
2. 在发行方官方索引按发行版、架构和镜像类型检索。记下来源和唯一匹配的文件名；不确定时停止，不从第三方索引猜哈希。
3. 解析官方种子；把“找到候选”“解析了元数据”“下载完成并通过发行方签名清单核验”分开记录。只有第三项是端到端通过。核验和取舍口径见 README.md：预览必须对上叶子文件，缺卷不算完整，界面语言不等于配音，哈希对上不等于能下完。
4. 不复制登录态、不启用远程管理、不修改路由或端口。未授权的私有索引、存储及发布流程不在此副本内。经官方 HTTPS 完成签名校验，不等于 P2P 已验证。
