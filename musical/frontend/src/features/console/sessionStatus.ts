

//




//





import type { SessionItem } from "../../lib/api/types";



export type SessionDot = "ok" | "warn" | "err" | "dim" | "info" | "wait";

















export function sessionDot(session: SessionItem | null, isDraft: boolean, unread = false): SessionDot {
  if (isDraft) {
    return "warn";
  }
  let dot: SessionDot;
  if (!session) {
    dot = "dim";
  } else {

    const status = session.last_turn_status ?? session.active_turn?.status;
    if (status === "failed" || status === "error" || status === "incomplete") {
      dot = "err";
    } else if (status === "completed") {
      dot = "ok";
    } else if (status === "cancelled") {

      dot = "dim";
    } else if (status === "waiting_human" || session.waiting_human) {




      dot = "wait";
    } else if (status) {

      dot = "warn";
    } else {
      dot = "ok";
    }
  }

  if (unread && dot === "ok") {
    return "info";
  }
  return dot;
}









export function sessionMetaFirstLabel(session: SessionItem | null | undefined): string {
  return session?.default_provider ?? session?.first_template_name ?? "—";
}
