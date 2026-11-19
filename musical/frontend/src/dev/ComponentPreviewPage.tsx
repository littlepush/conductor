import { useEffect } from "react";
import { useParams } from "react-router";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

import { FieldRow } from "../components/FieldRow";
import { SkinPreview } from "../components/SkinPreview";
import { LogoConductor } from "../components/logo/LogoConductor";
import { LogoMark17 } from "../components/logo/LogoMark17";
import { LogoMark40 } from "../components/logo/LogoMark40";
import { SessionItem } from "../features/console/SessionItem";
import { HumanBanner } from "../features/console/timeline/HumanBanner";
import { HumanRequestRow } from "../features/console/timeline/HumanRequestRow";
import { MsgUser } from "../features/console/timeline/MsgUser";
import { QueueRow } from "../features/console/timeline/QueueSection";
import {
  ArtifactRow,
  ThinkingRow,
  ToolCallRow,
} from "../features/console/timeline/rows";
import rowsStyles from "../features/console/timeline/rows.module.css";
import { ListEditor } from "../features/settings/templates/ListEditor";
import { StepNode } from "../features/settings/templates/StepNode";
import { applyFixtureMode, useFixture } from "../lib/fixture";
import { Composer } from "../features/console/Composer";
import type { ConsoleFixture } from "../features/console/consoleFixture";
import type { ServerEntry } from "../lib/api/types";
import { AdditionalInputItemSheet } from "./AdditionalInputsAnatomyPage";

// #/_dev/component/<名>：组件预览路由（仅 DEV 构建注册）。
// 每个组件按定稿尺寸挂在 [data-visual] 容器里，像素对比工程按容器截图
// （容器尺寸 = 定稿图 PNG 物理像素 ÷ 2，见方案 §4.7-4）。

interface ComponentSpec {
  width: number;
  height: number;
  /** 容器底色（组件定稿图的呈现底；缺省 bg-base） */
  background?: string;
  render: () => React.ReactNode;
}

/** 接管形态预览（Issue #204）：fixture 激活后渲染真实 Composer（带全部
 * Provider），等待 job 与草稿由 s2-takeover 的 apply() 种进 store。 */
const TAKEOVER_SERVER = {
  id: "srv_local",
  name: "local",
  baseUrl: "http://127.0.0.1:9",
  auth: { kind: "none" },
  createdAt: "2026-11-14T00:00:00Z",
} as unknown as ServerEntry;

function TakeoverComposerPreview() {
  const fx = useFixture<ConsoleFixture>();
  if (fx.kind !== "on") {
    return null;
  }
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  // Router 上下文由应用根提供（dev 预览路由挂在应用 Router 里，再包一层
  // MemoryRouter 会触发嵌套 Router 错误）
  return (
    <QueryClientProvider client={client}>
      <Composer
        server={TAKEOVER_SERVER}
        session={{ session_id: "cs_takeover" } as never}
        draftKey="cs_takeover"
      />
    </QueryClientProvider>
  );
}

const COMPONENTS: Record<string, ComponentSpec> = {
  "field-row": {
    width: 232,
    height: 46,
    render: () => <FieldRow label="LABEL" value="value" />,
  },
  /* Logo 颜色取 accent 随皮肤变化（components.md），预览容器显式给色 */
  "logo-mark-17": {
    width: 17,
    height: 17,
    render: () => (
      <div style={{ color: "var(--accent)" }}>
        <LogoMark17 />
      </div>
    ),
  },
  "logo-mark-40": {
    width: 40,
    height: 40,
    render: () => (
      <div style={{ color: "var(--accent)" }}>
        <LogoMark40 />
      </div>
    ),
  },
  "logo-conductor": {
    width: 400,
    height: 400,
    render: () => (
      <div style={{ color: "var(--accent)" }}>
        <LogoConductor />
      </div>
    ),
  },
  /* 皮肤缩略预览（components.md：200 × 132）；terminal 配色对设计稿基准图 */
  "skin-preview": {
    width: 200,
    height: 132,
    render: () => <SkinPreview skin="terminal" />,
  },
  /* 会话条目（components.md：236 × 54；基准图 C-Session_Item.png 474×110 @2x，
     容器按 PNG 物理像素 ÷ 2 = 237 × 55）；复刻定稿图：bg-elevated 底 + accent
     描边框 + 绿色圆点 + opencode 行（framed 呈现） */
  "session-item": {
    width: 237,
    height: 55,
    background: "var(--bg-elevated)",
    render: () => (
      <SessionItem
        dot="ok"
        title="把安装步骤整理成表格"
        provider="opencode"
        workdir="~/Projects/conductor"
        updatedAt={new Date(Date.now() - 2 * 60_000).toISOString()}
        framed
      />
    ),
  },
  /* 等待人工条目（2026-11-07 定稿）：wait = warn 色空心圆环 + 呼吸动画，
     与在途实心橙点在侧栏一眼可辨；像素对比时对比环境开减少动态效果，
     动画冻结、只比圆环形态 */
  "session-item-wait": {
    width: 237,
    height: 55,
    background: "var(--bg-elevated)",
    render: () => (
      <SessionItem
        dot="wait"
        title="补充：数据库选型确定后更新迁移章节"
        provider="kimi"
        workdir="~/Projects/conductor"
        updatedAt={new Date(Date.now() - 11 * 60_000).toISOString()}
        framed
      />
    ),
  },
  // ---------- U6：消息区六个组件（容器尺寸 = 基准图 PNG 物理像素 ÷ 2） ----------
  /* 用户消息（C-Msg_User 1520×99 → 760×49.5）：❯ 提示符 + 正文 + 附件 chip */
  "msg-user": {
    width: 760,
    height: 49.5,
    render: () => (
      <MsgUser
        serverId="srv_preview"
        sessionId="cs_preview"
        message={{
          id: 1,
          turn_id: "tn_preview",
          session_id: "cs_preview",
          message_id: "m_1",
          role: "user",
          subagent: null,
          origin: "podium",
          content: [
            {
              type: "resource_link",
              uri: "file:///Users/dev/Documents/file.txt",
              name: "file.txt",
            },
          ],
          text: "用户消息内容",
          synthetic_message_id: false,
          started_at: "2026-10-25T14:02:11",
          ended_at: "2026-10-25T14:02:11",
        }}
      />
    ),
  },
  /* 推理块行（C-Thinking_Row 800×50 → 400×25）：collapsed 态。
     行头组件不带卡壳（卡壳归 ThinkingBlock），预览在此补上 */
  "thinking-row": {
    width: 400,
    height: 25,
    render: () => (
      <div className={rowsStyles.thinkingCard}>
        <ThinkingRow
          durationSec={4.1}
          live={false}
          open={false}
          onToggle={() => undefined}
        />
      </div>
    ),
  },
  /* 工具调用行（C-ToolCall_Row 800×54 → 400×27）：collapsed 态 */
  "toolcall-row": {
    width: 400,
    height: 27,
    render: () => (
      <ToolCallRow
        server={{
          id: "preview",
          name: "preview",
          baseUrl: "http://127.0.0.1:9",
          auth: { type: "none" },
          createdAt: "",
        }}
        sessionId="cs_preview"
        turnId="tn_preview"
        workdir="/repo"
        tool={{
          turn_id: "tn_preview",
          tool_call_id: "tc_1",
          session_id: "cs_preview",
          subagent: null,
          title: "src/main.py",
          name: "Read",
          kind: "execute",
          action: "read_file",
          targets: ["/repo/src/main.py"],
          status: "completed",
          background: false,
          content: null,
          locations: null,
          started_at: "2026-10-25T14:00:00",
          ended_at: "2026-10-25T14:00:00.400",
        }}
      />
    ),
  },
  /* 产物行（C-Artifact_Row 800×52 → 400×26）：预览 👁 */
  "artifact-row": {
    width: 400,
    height: 26,
    render: () => (
      <ArtifactRow
        viewer={{
          serverId: "preview",
          sessionId: "cs_preview",
          workdir: "/repo",
        }}
        artifact={{
          turn_id: "tn_preview",
          session_id: "cs_preview",
          name: "plan",
          job_id: "jb_1",
          formatted: false,
          format: null,
          update_mode: "overwrite",
          consume: "always",
          content: "# 内容",
          created_at: "2026-10-25T14:00:00",
        }}
      />
    ),
  },
  /* 输入区接管形态（Issue #204，C-Composer-Human_Takeover 定稿 800×118）：
     declared · input 等待时 Composer 整体切人工应答——五下拉禁用（值保留）、
     附件行与 📎🎤 隐藏、共享输入盒 + [INTERRUPT][SUBMIT]。渲染真实 Composer，
     数据经 ?fixture=s2-takeover 种子注入（时间线等待 job + 模板态草稿） */
  "composer-takeover": {
    width: 800,
    height: 140,
    render: () => <TakeoverComposerPreview />,
  },
  /* 人工请求横幅：declared · verdict（Issue #204 二选一协议）——enum 步骤
     点选项即提交 {verdict}，无文本输入 / DECLINE / INTERRUPT（取消走主输入区
     STOP）；定稿 C-Human_Banner-Declared_Verdict（760×170） */
  "human-banner-verdict": {
    width: 761,
    height: 190,
    render: () => (
      <HumanBanner
        server={{
          id: "preview",
          name: "preview",
          baseUrl: "http://127.0.0.1:9",
          auth: { type: "none" },
          createdAt: "",
        }}
        sessionId="cs_preview"
        turnId="tn_preview"
        request={{
          kind: "verdict",
          title: "请给出审查结论",
          description: "",
          options: ["通过", "需修改"],
          inputs: [
            {
              name: "review_notes",
              content:
                "审查意见：登录流程缺少频控，建议在 auth 模块补充限流与验证码。",
            },
          ],
        }}
        requestId={null}
        waitKind="declared"
        stepLabel="human_review"
        onSubmitted={() => undefined}
        onError={() => undefined}
      />
    ),
  },
  /* 人工请求横幅：declared · input（Issue #204）——默认人工步骤的只读信息条，
     提交入口在主输入区（Composer 接管）；定稿 C-Human_Banner-Declared_Input
    （760×156） */
  "human-banner-declared": {
    width: 761,
    height: 180,
    render: () => (
      <HumanBanner
        server={{
          id: "preview",
          name: "preview",
          baseUrl: "http://127.0.0.1:9",
          auth: { type: "none" },
          createdAt: "",
        }}
        sessionId="cs_preview"
        turnId="tn_preview"
        request={{
          kind: "input",
          title: "请写下下一步指示",
          description: "",
          options: [],
          inputs: [
            {
              name: "review_notes",
              content:
                "审查意见：登录流程缺少频控，建议在 auth 模块补充限流与验证码。",
            },
          ],
        }}
        requestId={null}
        waitKind="declared"
        stepLabel="human_review"
        onSubmitted={() => undefined}
        onError={() => undefined}
      />
    ),
  },
  /* 人工请求横幅（C-Human_Banner 1522×264 → 761×132）：question 态。
     Issue #102 增补：选项说明两行呈现、DECLINE 旁加 INTERRUPT（终止整轮）；
     组件实际高度超出原 132px 基准（视觉对比按基准图裁剪，见 manifest 偏差清单） */
  "human-banner": {
    width: 761,
    height: 200,
    render: () => (
      <HumanBanner
        server={{
          id: "preview",
          name: "preview",
          baseUrl: "http://127.0.0.1:9",
          auth: { type: "none" },
          createdAt: "",
        }}
        sessionId="cs_preview"
        turnId="tn_preview"
        request={{
          kind: "question",
          title: "问题标题",
          description: "问题描述",
          options: ["选项 A", "选项 B"],
          questions: [
            {
              header: "问题标题",
              question: "问题描述",
              options: ["选项 A", "选项 B"],
              optionDetails: [
                { label: "选项 A", description: "选项 A 的说明文字" },
              ],
            },
          ],
        }}
        requestId="rq_xx"
        waitKind={null}
        stepLabel="step"
        onSubmitted={() => undefined}
        onError={() => undefined}
      />
    ),
  },
  /* 人工请求横幅：多问题态（questions 分组，2026-11-05；Issue #102 重做：
     标题不再取协议提示语、逐问输入框、multiSelect 多选、INTERRUPT）——
     走查与后续视觉基线用；每问选项或输入至少给一项，SUBMIT 才亮 */
  "human-banner-multi": {
    width: 761,
    height: 470,
    render: () => (
      <HumanBanner
        server={{
          id: "preview",
          name: "preview",
          baseUrl: "http://127.0.0.1:9",
          auth: { type: "none" },
          createdAt: "",
        }}
        sessionId="cs_preview"
        turnId="tn_preview"
        request={{
          kind: "question",
          title: "卡住的那一轮怎么处理？",
          description: "卡住的那一轮怎么处理？\n\n要改动哪些文件？",
          options: ["帮我取消", "我自己在界面点停止", "a.py", "b.py"],
          questions: [
            {
              header: "卡住的轮次",
              question: "卡住的那一轮怎么处理？",
              options: ["帮我取消", "我自己在界面点停止"],
              optionDetails: [
                { label: "帮我取消", description: "发 cancel 并确认终态" },
              ],
            },
            {
              header: "改动范围",
              question: "要改动哪些文件？",
              options: ["a.py", "b.py"],
              multiSelect: true,
            },
          ],
        }}
        requestId="rq_mm"
        waitKind={null}
        stepLabel="step"
        onSubmitted={() => undefined}
        onError={() => undefined}
      />
    ),
  },
  /* 代理提问记录行：已回答 + 用户答案回显（2026-11-11，Issue #120）——
     提交成功的应答由 podium 物化为 origin=human 消息，卡片就近回显 */
  "human-request-row-answered": {
    width: 761,
    height: 196,
    render: () => (
      <HumanRequestRow
        requestId="hr_1"
        kind="question"
        title="租户含义"
        description="「部署一个租户 yz」指的是哪种形态？「正式部署」的目标环境是哪个？"
        options={[
          "独立部署一套实例",
          "新增多租户能力",
          "先本地验证",
          "直接正式发布到 k8s",
        ]}
        answers={[
          "租户含义：选择「独立部署一套实例」，补充「租户就叫 yz」",
          "部署目标：选择「先本地验证」",
        ]}
        outcome="answered"
      />
    ),
  },
  /* 代理提问记录行：closed 终态（2026-11-07，Issue #66）——agent 对提问
     有内置计时器到点自动作答并继续，答案没有送达；走查与后续视觉基线用 */
  "human-request-row-closed": {
    width: 761,
    height: 132,
    render: () => (
      <HumanRequestRow
        requestId="hr_1"
        kind="question"
        title="Tool AskUserQuestion requires user interaction"
        description="用户选中 skill 后，如何让 agent 真正执行它？弹层的候选清单用哪个数据源？"
        options={[
          "文本内联前缀 (Recommended)",
          "结构化参数位",
          "chip 标签行 (Recommended)",
          "行内纯文本",
        ]}
        answers={[]}
        outcome="closed"
      />
    ),
  },
  // ---------- U8：画布组件（容器尺寸 = 基准图 PNG 物理像素 ÷ 2） ----------
  /* 步骤节点（C-Step_Node 382×160 → 191×80）：定稿图里节点本体相对容器
     偏 (1,1)（PNG 扫描证据 calibration/u8），包一层 1px 内边距复刻 */
  "step-node": {
    width: 191,
    height: 80,
    background: "var(--bg-base)",
    render: () => (
      <div style={{ padding: 1 }}>
        <StepNode
          name="step_id"
          stepType="agent"
          target="provider · agent"
          contract="badge"
          artifact="out"
        />
      </div>
    ),
  },
  /* 列表编辑器（C-List_Editor 642×172 → 321×86）：两行值 + 底部新增行 */
  "list-editor": {
    width: 321,
    height: 86,
    background: "var(--bg-base)",
    render: () => (
      <ListEditor values={["Value A", "Value B"]} onChange={() => undefined} />
    ),
  },
  "additional-input-item": {
    width: 720,
    height: 500,
    background: "var(--bg-base)",
    render: () => <AdditionalInputItemSheet />,
  },
  /* 排队条目行（C-Queue_Row 1400×56 → 700×28） */
  "queue-row": {
    width: 700,
    height: 28,
    render: () => (
      <QueueRow
        server={{
          id: "preview",
          name: "preview",
          baseUrl: "http://127.0.0.1:9",
          auth: { type: "none" },
          createdAt: "",
        }}
        sessionId="cs_preview"
        item={{
          queue_id: "qu_1",
          session_id: "cs_preview",
          created_at: "2026-10-25T14:02:40",
          provider: null,
          agent: null,
          thought_level: null,
          model: null,
          workdir: "/repo",
          prompt: [{ type: "text", text: "排队任务内容预览" }],
          conductor_template: null,
          preferred: false,
        }}
        index={0}
        busy={false}
        onRun={() => undefined}
        onEdit={() => undefined}
        onWithdraw={() => undefined}
      />
    ),
  },
};

export function ComponentPreviewPage() {
  const { name } = useParams();
  useEffect(() => applyFixtureMode(), []);

  const spec = name ? COMPONENTS[name] : undefined;
  if (!spec) {
    return (
      <div
        style={{
          padding: 24,
          color: "var(--text-dim)",
          fontFamily: "var(--font-mono)",
          fontSize: 11,
        }}
      >
        unknown component: {name ?? "(empty)"} · available:
        {Object.keys(COMPONENTS).join(", ")}
      </div>
    );
  }

  return (
    <div
      data-visual
      style={{
        width: spec.width,
        height: spec.height,
        background: spec.background ?? "var(--bg-base)",
        overflow: "hidden",
      }}
    >
      {spec.render()}
    </div>
  );
}
