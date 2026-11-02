# 版本方案

- 发布版本只认 git tag，格式 vX.Y.Z（如 v0.1.1）。tag 打在 main 上。
- 发版动作：在本地 main 分支运行 ./ci/bump-tag.sh，它按下面的顺序推导下一个
  版本并推送 tag；也可以直接指定版本：./ci/bump-tag.sh 0.2.0（升 minor / major
  时用）。tag 一推，流水线自动开始，mac 和 linux 两个 job 用这个版本打包，
  随后自动创建同版本的 GitLab Release，把 DMG 和 tar.gz 挂到 Release 页——
  安装包从 Releases 页下载，永久保存。
- 所有流水线（合并请求 / tag / 触发令牌）里的 job 全部自动执行，没有任何需要
  人工点击的节点；检查只在合并请求流水线做，main 分支不创建流水线（代码经
  MR 检查通过后才合入）；「手动」指的是手动创建流水线这个动作（推 tag），不是
  流水线里等人点的 job。
- 版本推导顺序：
  1. 命令行参数指定了版本（如 0.2.0）就用它；
  2. 否则看已有的 tag，取最新的（如 v0.1.1），patch 位加一 → v0.1.2；
  3. 一个 tag 都没有（首次发版）就用 podium/pyproject.toml 里的版本号，
     不做加一，直接当第一个发布版本。
- podium / musical 的 pyproject.toml 版本是本地手动构建的版本源，
  按里程碑人工同步；CI 打包不回写 pyproject，只通过 --version 注入。
- 发错了怎么办：删掉 tag（git push origin :refs/tags/vX.Y.Z）与对应
  Release（项目 Releases 页可删），修正后重推重跑；流水线里的 artifacts
  只是中间产物，7 天自动过期，正式下载入口永远是 Releases 页。
