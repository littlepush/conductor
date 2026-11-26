import { useCallback, useEffect, useRef, useState } from "react";

import { validateTemplateBody, type TemplateValidationReport } from "../../../lib/api/templates";
import type { ServerEntry } from "../../../lib/api/types";



//







export interface TemplateValidation {

  report: TemplateValidationReport | null;

  reportBody: string | null;

  pending: boolean;

  unavailable: boolean;

  serializedBody: string | null;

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

  const seqRef = useRef(0);

  useEffect(() => {
    const active = enabled && server !== null && serializedBody !== null;
    const seq = seqRef.current + 1;
    seqRef.current = seq;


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


export function firstIssue(report: TemplateValidationReport | null): string | null {
  if (!report) return null;
  return report.errors[0] ?? report.warnings[0] ?? null;
}
