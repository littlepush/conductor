"""配置读取与优先级合并。

优先级：命令行参数 > 环境变量 > 本地覆盖文件（~/.config/baton/baton.toml）。
本地覆盖只允许覆盖 catalog 条目的 command / extra_args / output_mode，
不能凭空新增 catalog 外的 provider。
（后续阶段实现，当前为 P0 骨架占位。）
"""
