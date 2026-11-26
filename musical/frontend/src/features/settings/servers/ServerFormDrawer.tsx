import { useEffect } from "react";

import { Button } from "../../../components/Button";
import { Drawer } from "../../../components/Drawer";
import { Icon } from "../../../components/icons";
import { IconButton } from "../../../components/IconButton";
import { Input } from "../../../components/Input";
import { ScrollViewport } from "../../../components/ScrollViewport";
import { Tabs } from "../../../components/Tabs";
import type { AuthConfig, ServerEntry } from "../../../lib/api/types";
import type { ProbeResult } from "./testConnection";
import { BASIC_WS_HINT } from "./testConnection";
import styles from "./ServerFormDrawer.module.css";








export type AuthType = AuthConfig["type"];


export interface ServerFormValues {
  name: string;
  baseUrl: string;
  authType: AuthType;
  credential: string;
}


export function formValuesFromServer(server: ServerEntry): ServerFormValues {
  switch (server.auth.type) {
    case "token":
      return { name: server.name, baseUrl: server.baseUrl, authType: "token", credential: server.auth.token };
    case "basic":
      return {
        name: server.name,
        baseUrl: server.baseUrl,
        authType: "basic",
        credential: `${server.auth.username}:${server.auth.password}`,
      };
    case "none":
      return { name: server.name, baseUrl: server.baseUrl, authType: "none", credential: "" };
  }
}


export function authFromForm(authType: AuthType, credential: string): AuthConfig {
  switch (authType) {
    case "token":
      return { type: "token", token: credential };
    case "basic": {
      const colon = credential.indexOf(":");
      return {
        type: "basic",
        username: colon >= 0 ? credential.slice(0, colon) : credential,
        password: colon >= 0 ? credential.slice(colon + 1) : "",
      };
    }
    case "none":
      return { type: "none" };
  }
}


export function validateForm(values: ServerFormValues): Partial<Record<"name" | "baseUrl" | "credential", string>> {
  const errors: Partial<Record<"name" | "baseUrl" | "credential", string>> = {};
  if (!values.name.trim()) {
    errors.name = "required";
  }
  try {
    const url = new URL(values.baseUrl);
    if (url.protocol !== "http:" && url.protocol !== "https:") {
      errors.baseUrl = "http(s) URL required";
    }
  } catch {
    errors.baseUrl = "invalid URL";
  }
  if (values.authType === "token" && !values.credential.trim()) {
    errors.credential = "required when auth = token";
  }
  if (values.authType === "basic") {
    const colon = values.credential.indexOf(":");
    if (colon <= 0 || colon === values.credential.length - 1) {
      errors.credential = "format user:password";
    }
  }
  return errors;
}

const AUTH_TABS: { key: AuthType; label: string }[] = [
  { key: "none", label: "NONE" },
  { key: "token", label: "TOKEN" },
  { key: "basic", label: "BASIC" },
];

interface ServerFormDrawerProps {
  open: boolean;

  editing: ServerEntry | null;
  values: ServerFormValues;
  onValuesChange: (patch: Partial<ServerFormValues>) => void;
  errors: Partial<Record<"name" | "baseUrl" | "credential", string>>;
  testing: boolean;
  testResult: ProbeResult | null;
  onTest: () => void;
  onSave: () => void;
  onClose: () => void;
}

export function ServerFormDrawer({
  open,
  editing,
  values,
  onValuesChange,
  errors,
  testing,
  testResult,
  onTest,
  onSave,
  onClose,
}: ServerFormDrawerProps) {

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [open, onClose]);

  const credentialDisabled = values.authType === "none";

  return (
    <Drawer open={open} onClose={onClose} width={340} className={styles.drawerPanel}>
      <div className={styles.head}>
        <span className={styles.title}>{editing ? "EDIT SERVER" : "ADD SERVER"}</span>
        <IconButton icon="x" size={15} label="Close panel" onClick={onClose} />
      </div>
      {
}
      <ScrollViewport className={styles.bodyScroll}>
      <div className={styles.body}>
        <div className={styles.label}>name</div>
        <Input
          ariaLabel="name"
          className={styles.field}
          style={{ marginBottom: 17 }}
          value={values.name}
          placeholder="e.g. gpu-02"
          error={errors.name ?? null}
          onChange={(name) => onValuesChange({ name })}
        />
        <div className={styles.label}>base url</div>
        <Input
          ariaLabel="base url"
          className={styles.field}
          style={{ marginBottom: 9 }}
          value={values.baseUrl}
          placeholder="https://host:4099"
          error={errors.baseUrl ?? null}
          onChange={(baseUrl) => onValuesChange({ baseUrl })}
        />
        <div className={styles.label}>AUTH TYPE</div>
        <Tabs
          fill
          className={styles.segmentedBox}
          tabs={AUTH_TABS}
          active={values.authType}
          onChange={(authType) => onValuesChange({ authType: authType as AuthType })}
        />
        {values.authType === "basic" && <div className={styles.basicHint}>{BASIC_WS_HINT}</div>}
        <div className={`${styles.label} ${credentialDisabled ? styles.labelDisabled : ""}`}>api token</div>
        <Input
          ariaLabel="api token"
          type="password"
          className={styles.field}
          style={{ marginBottom: 4 }}
          value={values.credential}
          placeholder="required when auth = token / basic"
          disabled={credentialDisabled}
          error={errors.credential ?? null}
          onChange={(credential) => onValuesChange({ credential })}
        />
        <Button block variant="ghost" className={styles.testButton} disabled={testing} onClick={onTest}>
          <Icon name="activity" size={13} />
          {testing ? "TESTING…" : "TEST CONNECTION"}
        </Button>
        {testResult && (
          <div className={styles.result}>
            <span className={styles.resultLine}>
              <span className={testResult.rest.ok ? styles.markOk : styles.markErr}>
                {testResult.rest.line.slice(0, 1)}
              </span>
              {testResult.rest.line.slice(1)}
            </span>
            {testResult.ws && (
              <span className={styles.resultLine}>
                <span className={testResult.ws.ok ? styles.markOk : styles.markErr}>{testResult.ws.line.slice(0, 1)}</span>
                {testResult.ws.line.slice(1)}
              </span>
            )}
          </div>
        )}
        <div className={styles.divider} />
        <Button block className={styles.saveButton} onClick={onSave}>
          SAVE SERVER
        </Button>
      </div>
      </ScrollViewport>
    </Drawer>
  );
}


export const EMPTY_FORM: ServerFormValues = { name: "", baseUrl: "", authType: "none", credential: "" };
