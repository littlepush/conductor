"""工具行为归一化：通用映射表 + shell 命令语义分析（action / targets）。

映射优先级（设计文档 §2.6.1）：
1. provider 兼容补丁的显式映射（最准，补丁层在 resolve 之前自行处理）；
2. 本文件的内置通用映射表 + analyze_command 命令语义分析；
3. agent 自带的 ACP kind 粗映射；
4. 兜底 other，raw 保留原始输入。

原则：尽力而为的翻译——判定不了就标 other，绝不瞎猜、绝不因映射失败丢事件。

shell 命令语义分析（analyze_command）的规则——targets 误报治理定稿：
- 按 | ; && || & 切分成段，每段独立判定（管道后段的 sed/grep 的 pattern
  也要丢，只看 tokens[0] 的旧实现漏掉了全部管道形态）；
- 重定向只在语法位置认：> >> &> &>> 2> 等操作符 token 的下一个 token 才是
  目标，/dev/null 与 fd 复制（2>&1）视为丢弃，不算写；旧实现扫整串有没有
  ">"，把 `ls ... 2>/dev/null`、含比较符的内嵌 python 全判成了 write_file；
- heredoc 体在分词前整段剔除（内嵌脚本的代码 token 一律不嗅探，
  `json.load(open(...))`、`1.5;` 这类没有语义信号可救）；
- 输入与输出分离：FILES 行语义是「改动过的文件」，只报输出方向的文件（重定向
  目的地 / tee·cp·mv 的目的地 / rm 的实参 / sed -i 的文件）进 targets，
  `cat a b > c` 只报 c；
- token 卫生：目标必须过字符白名单（拒绝 ;|&$() 等一切 shell 元字符）、
  拒绝 URL / glob / 纯数字，~ 按 baton 所在主机展开（与 agent 同机）；
- 读 / 搜 / 执行 / 取类动作只报各自命令的文件实参，execute 类不报 targets
  （旧实现「含 / 或带扩展名就算路径」的通配嗅探是垃圾 targets 的主要来源）。
"""

from __future__ import annotations

import os
import re
import shlex

from baton.events import (
    ACTION_DELETE_FILE,
    ACTION_EDIT_FILE,
    ACTION_EXECUTE,
    ACTION_FETCH,
    ACTION_MOVE_FILE,
    ACTION_OTHER,
    ACTION_READ_FILE,
    ACTION_SEARCH,
    ACTION_SPAWN_SUBAGENT,
    ACTION_SWITCH_MODE,
    ACTION_THINK,
    ACTION_WRITE_FILE,
)

# ---- 第 2 层：内置通用工具名映射（小写匹配）----

NAME_ACTIONS: dict[str, str] = {
    # 读
    "read": ACTION_READ_FILE,
    "readfile": ACTION_READ_FILE,
    "cat": ACTION_READ_FILE,
    "head": ACTION_READ_FILE,
    "tail": ACTION_READ_FILE,
    "bat": ACTION_READ_FILE,
    "less": ACTION_READ_FILE,
    "view": ACTION_READ_FILE,
    # 写 / 改
    "write": ACTION_WRITE_FILE,
    "writefile": ACTION_WRITE_FILE,
    "tee": ACTION_WRITE_FILE,
    "edit": ACTION_EDIT_FILE,
    "editfile": ACTION_EDIT_FILE,
    "multiedit": ACTION_EDIT_FILE,
    "patch": ACTION_EDIT_FILE,
    "apply_patch": ACTION_EDIT_FILE,
    # 删 / 移
    "rm": ACTION_DELETE_FILE,
    "remove": ACTION_DELETE_FILE,
    "delete": ACTION_DELETE_FILE,
    "unlink": ACTION_DELETE_FILE,
    "mv": ACTION_MOVE_FILE,
    "move": ACTION_MOVE_FILE,
    "rename": ACTION_MOVE_FILE,
    # 搜
    "grep": ACTION_SEARCH,
    "rg": ACTION_SEARCH,
    "ripgrep": ACTION_SEARCH,
    "glob": ACTION_SEARCH,
    "find": ACTION_SEARCH,
    "search": ACTION_SEARCH,
    "ls": ACTION_SEARCH,
    # 执行
    "bash": ACTION_EXECUTE,
    "sh": ACTION_EXECUTE,
    "shell": ACTION_EXECUTE,
    "zsh": ACTION_EXECUTE,
    "execute": ACTION_EXECUTE,
    "exec": ACTION_EXECUTE,
    "run": ACTION_EXECUTE,
    "cmd": ACTION_EXECUTE,
    "powershell": ACTION_EXECUTE,
    # 想
    "think": ACTION_THINK,
    "plan": ACTION_THINK,
    "todowrite": ACTION_THINK,
    "todoread": ACTION_THINK,
    # 取
    "fetch": ACTION_FETCH,
    "webfetch": ACTION_FETCH,
    "curl": ACTION_FETCH,
    "wget": ACTION_FETCH,
    "http": ACTION_FETCH,
    # 派生 / 模式
    "task": ACTION_SPAWN_SUBAGENT,
    "agent": ACTION_SPAWN_SUBAGENT,
    "delegate": ACTION_SPAWN_SUBAGENT,
    "spawn": ACTION_SPAWN_SUBAGENT,
    "switch_mode": ACTION_SWITCH_MODE,
    "setmode": ACTION_SWITCH_MODE,
}

# ---- 第 3 层：ACP kind 粗映射（kind 与 action 同名集合的直接对应）----

KIND_ACTIONS: dict[str, str] = {
    "read": ACTION_READ_FILE,
    "edit": ACTION_EDIT_FILE,
    "delete": ACTION_DELETE_FILE,
    "move": ACTION_MOVE_FILE,
    "search": ACTION_SEARCH,
    "execute": ACTION_EXECUTE,
    "think": ACTION_THINK,
    "fetch": ACTION_FETCH,
    "switch_mode": ACTION_SWITCH_MODE,
    "other": ACTION_OTHER,
}

# shell 类工具名（行为以 rawInput 里的命令串分析为准）
_SHELL_LIKE = {"bash", "sh", "shell", "zsh", "execute", "exec", "run", "cmd", "powershell"}

# 读/搜/取类工具还带命令串时，按命令侧文件实参补 targets（如 Grep 工具带
# grep 命令）。execute/other 不做——未知命令的参数没有语义，嗅探必是误报。
_COMMAND_ASSIST_ACTIONS = {ACTION_READ_FILE, ACTION_SEARCH, ACTION_FETCH}


def resolve(
    name: str | None, raw_input: object, acp_kind: str | None, workdir: str
) -> tuple[str, list[str]]:
    """按优先级映射一个工具调用 → (action, targets)。

    name      工具的程序名（ACP ToolCall.name，缺则用 title）
    raw_input 工具原始入参（任意 JSON 值，通常是 dict）
    acp_kind  agent 自报的 ACP kind（可能为 None）
    workdir   相对路径的解析基准（--workdir）

    使用示例（baton 内部，normalizer 与补丁层的统一入口）：

    >>> resolve("Read", {"file_path": "src/a.py"}, "read", "/ws")
    ('read_file', ['/ws/src/a.py'])
    >>> resolve("Bash", {"command": "cat a.md > b.md"}, None, "/ws")
    ('write_file', ['/ws/b.md'])
    """
    action = ACTION_OTHER
    lowered = (name or "").strip().lower()
    command = _find_command_string(raw_input)

    # shell 类工具：命令串语义分析（无命令串的 pending 帧退回名字映射，
    # 不嗅探 token——pending 帧通常只有 title，猜不出目标）
    if lowered in _SHELL_LIKE:
        if command:
            analyzed_action, tokens = analyze_command(command)
            return analyzed_action, [to_absolute(t, workdir) for t in tokens]
        if lowered in NAME_ACTIONS:
            action = NAME_ACTIONS[lowered]
        return action, _structured_targets(raw_input, workdir)

    if lowered in NAME_ACTIONS:
        action = NAME_ACTIONS[lowered]

    # 第 3 层：ACP kind 粗映射（映射仍为 other 时才看）
    if action == ACTION_OTHER and acp_kind:
        action = KIND_ACTIONS.get(acp_kind, ACTION_OTHER)

    # 第 4 层：兜底 other（由初始值承担）
    targets = _structured_targets(raw_input, workdir)
    if not targets and command and action in _COMMAND_ASSIST_ACTIONS:
        _, tokens = analyze_command(command)
        targets = [to_absolute(t, workdir) for t in tokens]
    return action, targets


# ---- shell 命令语义分析 ----

# 重定向操作符 token。shlex 的 punctuation 模式把 > >> &> 2> 等切成立 token，
# fd 数字可能粘在操作符上（2>）也可能独立成词（2 >），两种形态都认。
_REDIRECT_OP = re.compile(r"^(?P<fd>\d*)(?P<op>>>|>|&>>|&>|>&|>\||<)$")

# 段分隔符（管道 / 顺序 / 后台）
_STAGE_SEPARATORS = {"|", "||", ";", "&&", "&", "|&"}

# 命令前缀词：跳过后才到真正的主角（xargs 之后的命令才是行为主体）
_PREFIX_WORDS = {"sudo", "env", "nohup", "nice", "time", "timeout", "xargs", "command", "exec"}

# 选项后跟一个实参、且该实参不是文件目标的（选项本身以 - 开头已跳过）
_FLAG_ARGS: dict[str, frozenset[str]] = {
    "grep": frozenset({"-e", "--regexp", "--exclude"}),
    "egrep": frozenset({"-e", "--regexp"}),
    "fgrep": frozenset({"-e", "--regexp"}),
    "rg": frozenset({"-e", "--regexp", "-g", "--glob", "--pre"}),
    "sed": frozenset({"-f", "--file", "-e"}),
    "awk": frozenset({"-f", "--file", "-i"}),
    "head": frozenset({"-n"}),
    "tail": frozenset({"-n"}),
    "curl": frozenset({"-H", "-A", "-d", "--data", "-u", "-X", "--retry", "-m", "--max-time"}),
    "wget": frozenset({"-o", "--output-file", "-q", "--timeout"}),
}

# 读取类命令（文件实参 = 读目标；sed 的 -i 升级为 edit，单列）
_READ_HEADS = {"cat", "head", "tail", "less", "bat", "nl", "wc", "od", "md5sum", "sha1sum"}
# 搜侧命令（文件实参只是搜索范围，报出供排障；action 是 search 不进 FILES）
_SEARCH_HEADS = {"grep", "egrep", "fgrep", "rg", "find", "fd", "ls", "diff"}
# 首个位置实参是表达式 / pattern、不是路径的命令（find 的首实参是起点目录，不在此列）
_EXPR_HEADS = {"sed", "awk", "grep", "egrep", "fgrep", "rg"}
# 写入类命令（文件实参 = 写目标）
_WRITE_HEADS = {"tee", "touch", "truncate", "install"}
_MOVE_HEADS = {"mv", "rename"}
_DELETE_HEADS = {"rm", "rmdir", "unlink", "shred"}

# 行为权重：写入类 > 读取 > 搜 > 取 > 执行（多段命令取最重的一段）
_ACTION_RANK: dict[str, int] = {
    ACTION_EDIT_FILE: 5,
    ACTION_WRITE_FILE: 5,
    ACTION_MOVE_FILE: 5,
    ACTION_DELETE_FILE: 5,
    ACTION_READ_FILE: 4,
    ACTION_SEARCH: 3,
    ACTION_FETCH: 2,
    ACTION_EXECUTE: 1,
    ACTION_OTHER: 0,
}

# token 卫生：路径字符白名单（拒绝一切 shell 元字符与空白），
# URL scheme / glob / 纯数字（版本号、CSS 数值）全拒
_PATH_CHARS = re.compile(r"^[A-Za-z0-9._~/@+,-]+$")
_URL_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
_NUMBERISH = re.compile(r"^[0-9][0-9.]*$")


def analyze_command(command: str) -> tuple[str, list[str]]:
    """shell 命令串 → (action, 目标 token 列表)。

    目标 token 保持命令里的原样（相对/绝对/~ 均可），绝对化由调用方按
    workdir 处理（normalizer / resolve 的统一出口 to_absolute）。规则见
    模块 docstring；判定不了的目标宁缺毋滥。

    多段（管道 / 顺序）选取：有文件实参的段里按行为权重取最重（写 > 读 >
    搜）；全都无实参时（`ls | head` 这类消费 stdin 的尾段）保第一个非 other
    段的标签——`head` 无实参只读 stdin，不该把整条命令抬成 read_file。
    """
    tokens = _tokenize(_strip_heredocs(command))
    if not tokens:
        return ACTION_OTHER, []
    stages = [_analyze_stage(stage) for stage in _split_stages(tokens)]
    with_targets = [(action, targets) for action, targets in stages if targets]
    if with_targets:
        best = max(with_targets, key=lambda item: _ACTION_RANK.get(item[0], 0))
    else:
        best = next(
            ((action, targets) for action, targets in stages if action != ACTION_OTHER),
            (ACTION_OTHER, []),
        )
    # 执行 / 取 / 判定不了：不报 targets（未知命令的参数没有语义）
    if best[0] in (ACTION_OTHER, ACTION_EXECUTE, ACTION_FETCH):
        return best[0], []
    return best


def _analyze_stage(tokens: list[str]) -> tuple[str, list[str]]:
    """一个管道段 → (action, 该动作对应的目标 token)。"""
    if not tokens:
        return ACTION_OTHER, []
    redirects, rest = _extract_redirects(tokens)
    body = _drop_prefixes(rest)
    if not body:
        return (ACTION_WRITE_FILE, redirects) if redirects else (ACTION_OTHER, [])
    head = body[0]

    # sed / awk：就地编辑优先于重定向判定（sed -i ... 2>/dev/null 是 edit 不是写 /dev/null）
    if head in ("sed", "awk"):
        flags = [t for t in body[1:] if t.startswith("-")]
        in_place = head == "sed" and any(f.startswith(("-i", "--in-place")) for f in flags)
        if head == "awk" and any(f.startswith(("-i", "--include")) for f in flags):
            in_place = True
        args, _ = _positional(body, head)
        if in_place:
            return ACTION_EDIT_FILE, [a for a in args if _plausible_path(a)]
        if head == "sed":
            return ACTION_READ_FILE, [a for a in args if _plausible_path(a)]
        return ACTION_OTHER, []

    # 写入类专用命令（tee/touch/… 与 rm/mv/cp 家族）
    stage_action, stage_targets = _write_head_action(body, head, redirects)
    if stage_action != ACTION_OTHER:
        return stage_action, stage_targets

    # 重定向写：任何段只要把 stdout/stderr 落到真实文件就是写（echo/printf/cat/…）
    if redirects:
        return ACTION_WRITE_FILE, redirects

    # 读 / 搜
    if head in _READ_HEADS:
        args, _ = _positional(body, head)
        return ACTION_READ_FILE, [a for a in args if _plausible_path(a)]
    if head in _SEARCH_HEADS:
        args, _ = _positional(body, head)
        return ACTION_SEARCH, [a for a in args if _plausible_path(a)]

    # curl/wget 的 -o/--output 是写文件；否则 fetch
    if head in ("curl", "wget"):
        outputs = _output_flag_targets(body)
        if outputs:
            return ACTION_WRITE_FILE, outputs
        return ACTION_FETCH, []

    return ACTION_EXECUTE, []


def _write_head_action(body: list[str], head: str, redirects: list[str]) -> tuple[str, list[str]]:
    """写入类命令的段判定；非写入类命令返回 (other, [])。

    cp/mv 只报目的地（源文件是被读的一方）；rm 报全部实参；tee 报全部实参。
    段内还有重定向时并入写目标（tee f > g 两个都是写）。
    """
    targets: list[str] = []
    if head in _WRITE_HEADS:
        args, _ = _positional(body, head)
        targets = [a for a in args if _plausible_path(a)]
        action = ACTION_WRITE_FILE
    elif head == "cp":
        args, _ = _positional(body, head)
        files = [a for a in args if _plausible_path(a)]
        # cp src dst：只有目的地是写目标（源文件只是被读）
        targets = files[-1:] if len(files) >= 2 else []
        action = ACTION_WRITE_FILE if targets else ACTION_OTHER
    elif head == "dd":
        # dd 的输出走 of=FILE；conv=… 之类带 = 的 token 卫生已拒
        targets = [t[3:] for t in body[1:] if t.startswith("of=") and _plausible_path(t[3:])]
        action = ACTION_WRITE_FILE if targets else ACTION_OTHER
    elif head in _MOVE_HEADS:
        args, _ = _positional(body, head)
        files = [a for a in args if _plausible_path(a)]
        targets = files[-1:] if len(files) >= 2 else []
        action = ACTION_MOVE_FILE if targets else ACTION_OTHER
    elif head in _DELETE_HEADS:
        args, _ = _positional(body, head)
        targets = [a for a in args if _plausible_path(a)]
        action = ACTION_DELETE_FILE if targets else ACTION_OTHER
    else:
        return ACTION_OTHER, []
    if redirects:
        action = ACTION_WRITE_FILE
        for redirect in redirects:
            if redirect not in targets:
                targets.append(redirect)
    return action, targets


def _output_flag_targets(body: list[str]) -> list[str]:
    """curl/wget 的 -o / --output / --output-document=FILE 取输出文件。"""
    outputs: list[str] = []
    skip = False
    for token in body[1:]:
        if skip:
            skip = False
            if _plausible_path(token):
                outputs.append(token)
            continue
        if token in ("-o", "--output"):
            skip = True
            continue
        if token.startswith("--output-document=") and _plausible_path(token[19:]):
            outputs.append(token[19:])
    return outputs


def _positional(body: list[str], head: str) -> tuple[list[str], bool]:
    """段内位置实参（去掉选项、选项实参、表达式 / pattern 首实参）。

    返回 (实参列表, 表达式是否已由选项实参消耗)。sed -f script / grep -e pat
    把表达式放在选项实参里时，剩下的首实参已经是文件，不能再丢。
    """
    skip_next = _FLAG_ARGS.get(head, frozenset())
    positional: list[str] = []
    expr_consumed = False
    skip = False
    for token in body[1:]:
        if skip:
            skip = False
            if head in _EXPR_HEADS and not expr_consumed:
                expr_consumed = True
            continue
        if token in skip_next:
            skip = True
            continue
        if token.startswith("-") and token != "-":
            continue
        positional.append(token)
    # sed 脚本 / grep pattern 是第一个位置实参，丢掉（含 macOS sed -i '' 的空串）
    if head in _EXPR_HEADS and positional and not expr_consumed:
        positional = [t for t in positional if t.strip()]
        positional = positional[1:] if positional else []
    return positional, expr_consumed


def _extract_redirects(tokens: list[str]) -> tuple[list[str], list[str]]:
    """从 token 流抽出重定向写目标，返回 (写目标列表, 其余 token)。

    /dev/null（丢弃）、fd 复制（2>&1 / >&1）、输入重定向（<）都不算写。
    """
    redirects: list[str] = []
    rest: list[str] = []
    index = 0
    while index < len(tokens):
        token = tokens[index]
        match = _REDIRECT_OP.match(token)
        if not match:
            rest.append(token)
            index += 1
            continue
        op = match.group("op")
        target = tokens[index + 1] if index + 1 < len(tokens) else None
        index += 2 if target is not None else 1
        if op == "<" or target is None:
            continue
        # fd 复制：>&1 / 2>&1（目标以 & 开头或是纯数字）
        if target.startswith("&") or (op == ">&" and target.isdigit()):
            continue
        # /dev/null 是丢弃，不是写文件
        if target.rstrip("/") == "/dev/null":
            continue
        redirects.append(target)
    return redirects, rest


def _split_stages(tokens: list[str]) -> list[list[str]]:
    """按管道 / 顺序分隔符切段；空段丢弃。"""
    stages: list[list[str]] = []
    current: list[str] = []
    for token in tokens:
        if token in _STAGE_SEPARATORS:
            if current:
                stages.append(current)
            current = []
        else:
            current.append(token)
    if current:
        stages.append(current)
    return stages


def _drop_prefixes(tokens: list[str]) -> list[str]:
    """剥掉命令前缀（环境变量赋值 / sudo / timeout 30 / xargs …）。"""
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if re.match(r"^[A-Za-z_]\w*=", token):
            index += 1
            continue
        if token in _PREFIX_WORDS:
            index += 1
            if token == "timeout" and index < len(tokens):
                # timeout 的时长实参（30 / 1.5s / 2m）一并跳过
                if re.match(r"^\d+(\.\d+)?[smh]?$", tokens[index]):
                    index += 1
            elif token == "env" and index < len(tokens) and tokens[index] == "-u":
                index += 2
            continue
        break
    return tokens[index:]


_HEREDOC_START = re.compile(r"<<-?\s*(?P<q>['\"]?)(?P<mark>[A-Za-z_][A-Za-z0-9_-]*)\1")


def _strip_heredocs(command: str) -> str:
    """把 heredoc 体（<<MARK … MARK）整段从命令串里剔除。

    heredoc 体是内嵌脚本（python / sql / 文本），里面的代码 token 一律没有
    路径语义，分词前剔除可以彻底解决内嵌脚本的误报。找不到结束标记的残缺
    heredoc 剔到串尾。
    """
    pieces: list[str] = []
    consumed = 0
    for match in _HEREDOC_START.finditer(command):
        if match.start() < consumed:
            continue
        marker = match.group("mark")
        end_marker = re.compile(rf"(?m)^[ \t]*{re.escape(marker)}[ \t]*$")
        end = end_marker.search(command, match.end())
        pieces.append(command[consumed : match.start()])
        consumed = end.end() if end else len(command)
    pieces.append(command[consumed:])
    return "".join(pieces)


def _tokenize(command: str) -> list[str]:
    """shell 风格分词：引号归一 + ;|&<> 成为独立 token（重定向判定依赖它）。"""
    lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    try:
        return list(lexer)
    except ValueError:
        # 引号不闭合等残缺命令：结构不可信，宁可判 other 也不猜
        return []


def _plausible_path(token: str) -> bool:
    """token 是否配当路径：字符白名单 + 拒 URL / glob / 纯数字 / 裸选项。"""
    if not token or token in {".", "..", "-", "/"}:
        return False
    if token.startswith("-"):
        return False
    if not _PATH_CHARS.match(token):
        return False
    if "://" in token or _URL_SCHEME.match(token):
        return False
    return not _NUMBERISH.match(token)


def to_absolute(path: str, workdir: str) -> str:
    """相对路径按 workdir 解析为绝对路径；已是绝对路径原样规范化。

    ~ 前缀按 baton 所在主机展开（baton 与 agent 同机运行，展开结果一致）。
    """
    expanded = os.path.expanduser(path)
    if os.path.isabs(expanded):
        return os.path.normpath(expanded)
    return os.path.normpath(os.path.join(workdir, expanded))


def _find_command_string(raw_input: object) -> str | None:
    """从工具入参里找命令串（常见键名，尽量不猜）。"""
    if not isinstance(raw_input, dict):
        return None
    for key in ("command", "cmd", "script", "shell"):
        value = raw_input.get(key)
        if isinstance(value, str) and value.strip():
            return value
    return None


def clean_targets(targets: list[str], workdir: str) -> list[str]:
    """过滤掉不能当"改动文件"上报的 targets：工作目录本身与目录路径。

    背景（GitLab Issue #40）：opencode 的 shell 工具会把当前目录上报为 location，
    合并进 targets 后展示端把它当"改动文件"列出，点击按文件读取必然 404。
    目录本身（os.path.isdir 命中）同样不是文件，一并过滤。
    """
    workdir_abs = os.path.abspath(workdir)
    cleaned: list[str] = []
    for path in targets:
        abs_path = os.path.abspath(path)
        if abs_path == workdir_abs:
            continue
        if os.path.isdir(abs_path):
            continue
        if path not in cleaned:
            cleaned.append(path)
    return cleaned


def _structured_targets(raw_input: object, workdir: str) -> list[str]:
    """从工具入参的结构化键提取目标文件路径（file_path / path / …）。

    结构化键是 provider 明确声明的目标，可信度远高于命令串嗅探；命令串
    里的路径状 token 不在这里处理（见 analyze_command）。
    """
    paths: list[str] = []

    def push(value: object) -> None:
        if isinstance(value, str) and value.strip() and _plausible_path(value.strip()):
            paths.append(to_absolute(value.strip(), workdir))

    if isinstance(raw_input, dict):
        for key in ("file_path", "path", "target_file", "filepath", "file", "notebook_path"):
            value = raw_input.get(key)
            if isinstance(value, str):
                push(value)
            elif isinstance(value, list):
                for item in value:
                    push(item)
    elif isinstance(raw_input, str):
        push(raw_input)
    # 去重保序（file_path 与 path 可能指向同一文件）
    seen: set[str] = set()
    return [p for p in paths if not (p in seen or seen.add(p))]
