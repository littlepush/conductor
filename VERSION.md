# 版本方案

- 发布版本只认 git tag，格式 vX.Y.Z（如 v0.1.1）。tag 打在 main 上。
- 发版动作：在本地 main 分支运行 ./ci/bump-tag.sh，它按下面的顺序推导下一个
  版本，用 glab 在 GitLab 上创建 tag，然后持续打印 tag 流水线的链接与状态；
  也可以直接指定版本：./ci/bump-tag.sh 0.2.0；自动推导时可以用 --major /
  --minor / --patch（默认 patch）指定升哪一位；加 --dry-run 只做检查与推导、
  不真正建 tag。tag 创建后流水线自动开始，mac 和 linux 两个 job 用这个版本
  打包，随后自动创建同版本的 GitLab Release，把 DMG 和 tar.gz 挂到 Release
  页——安装包从 Releases 页下载，永久保存。mac job 产出的 DMG 为已签名并公证
  的产物（凭证常驻 mac 构建机，见 stand/README 的「签名与公证的一次性准备」）。
- 所有流水线（合并请求 / tag / 触发令牌）里的 job 全部自动执行，没有任何需要
  人工点击的节点；检查只在合并请求流水线做，main 分支不创建流水线（代码经
  MR 检查通过后才合入）；「手动」指的是手动创建流水线这个动作（建 tag），不是
  流水线里等人点的 job。
- 版本推导顺序：
  1. 命令行参数指定了版本（如 0.2.0）就用它；
  2. 否则看 GitLab releases 里最新的版本（如 v0.1.1），按 --major / --minor /
     --patch（默认 patch）指定的位加一，更低的位归零 → v0.1.2；
  3. 一个 release 都没有（首次发版）就用 podium/pyproject.toml 里的版本号，
     不做加一，直接当第一个发布版本。
- podium / musical 的 pyproject.toml 版本是本地手动构建的版本源，
  按里程碑人工同步；CI 打包不回写 pyproject，只通过 --version 注入。
- 发错了怎么办：删掉 tag（GitLab 的 tags 页可删，或 glab 调 DELETE
  /projects/:id/repository/tags/:name）与对应
  Release（项目 Releases 页可删），修正后重推重跑；流水线里的 artifacts
  只是中间产物，7 天自动过期，正式下载入口永远是 Releases 页。
