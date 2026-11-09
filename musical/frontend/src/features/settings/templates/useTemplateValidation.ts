import { useCallback, useEffect, useRef, useState } from "react";

import { validateTemplateBody, type TemplateValidationReport } from "../../../lib/api/templates";
import type { ServerEntry } from "../../../lib/api/types";

// 模板校验的数据源 hook（模板校验单点化，Issue #92）：校验规则只在 podium
// 服务端实现一份（POST /api/templates/validate），编辑器只负责调用与展示。
//
// 行为约定（设计文档《模板校验单点化方案》）：
// - 草稿变更后防抖 500ms 调用校验接口；结果标注对应的草稿内容（reportBody），
//   消费方用它判断「当前草稿是否已有新鲜结果」；
// - 仅请求发不出去 / 服务不可达时置 unavailable，此时不禁用保存——保存接口
//   的 400 template_invalid 仍是最终拒收手段；
// - enabled=false（fixture 定稿图复刻等离线场景）不发任何请求。

export interface TemplateValidation {
  /** 最近一次校验结果；null = 尚无结果（校验中 / 未启用 / 请求失败）。 */
  report: TemplateValidationReport | null;
  /** report 对应的草稿序列化串；与当前草稿不一致说明结果已过期（校验中）。 */
  reportBody: string | null;
  /** 是否有校验请求在途。 */
  pending: boolean;
  /** 校验服务不可达（网络失败 / 服务重启窗口）。 */
  unavailable: boolean;
  /** 当前草稿的序列化串（hook 内部已算好，消费方直接比较）。 */
  serializedBody: string | null;
  /** 强制立即校验（保存前草稿变化时调用）；不可达时返回 null。 */
  refresh: () => Promise<TemplateValidationReport | null>;
}

const DEBOUNCE_MS = 500;

export function useTemplateValidation(
  server: ServerEntry | null,
  body: Record<string, unknown> | null,
  enabled: boolean,
): TemplateValidation {
  const serializedBody = body ? JSON.stringify(body) : null;
  const [report, setReport] = useState<TemplateValidationReport | null>(null);
  const [reportBody, setReportBody] = useState<string | null>(null);
  const [pending, setPending] = useState(false);
  const [unavailable, setUnavailable] = useState(false);
  // 响应序号：依赖每次变化都递增，在途请求的结果一律过期丢弃
  const seqRef = useRef(0);

  useEffect(() => {
    const active = enabled && server !== null && serializedBody !== null;
    const seq = seqRef.current + 1;
    seqRef.current = seq;
    // 状态变更全部在定时器回调里做（effect 体内同步 setState 会触发级联渲染，
    // react-hooks/set-state-in-effect）；停用 / 清空时用 0ms 定时器异步复位
    const timer = setTimeout(
      () => {
        if (!active) {
          setReport(null);
          setReportBody(null);
          setPending(false);
          setUnavailable(false);
          return;
        }
        setPending(true);
        setUnavailable(false);
        validateTemplateBody(server!, JSON.parse(serializedBody!))
          .then((result) => {
            if (seqRef.current !== seq) return;
            setReport(result);
            setReportBody(serializedBody!);
          })
          .catch(() => {
            if (seqRef.current !== seq) return;
            setUnavailable(true);
          })
          .finally(() => {
            if (seqRef.current !== seq) return;
            setPending(false);
          });
      },
      active ? DEBOUNCE_MS : 0,
    );
    return () => clearTimeout(timer);
  }, [enabled, server, serializedBody]);

  const refresh = useCallback((): Promise<TemplateValidationReport | null> => {
    if (!enabled || !server || serializedBody === null) {
      return Promise.resolve(null);
    }
    const seq = seqRef.current + 1;
    seqRef.current = seq;
    setPending(true);
    setUnavailable(false);
    return validateTemplateBody(server, JSON.parse(serializedBody))
      .then((result) => {
        if (seqRef.current === seq) {
          setReport(result);
          setReportBody(serializedBody);
        }
        return result;
      })
      .catch(() => {
        if (seqRef.current === seq) {
          setUnavailable(true);
        }
        return null;
      })
      .finally(() => {
        if (seqRef.current === seq) {
          setPending(false);
        }
      });
  }, [enabled, server, serializedBody]);

  return { report, reportBody, pending, unavailable, serializedBody, refresh };
}

/** 取状态栏一句话展示的条目：error 优先，其次 warning；都没有返回 null。 */
export function firstIssue(report: TemplateValidationReport | null): string | null {
  if (!report) return null;
  return report.errors[0] ?? report.warnings[0] ?? null;
}
