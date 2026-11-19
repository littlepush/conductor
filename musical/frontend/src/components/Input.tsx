import { forwardRef } from "react";

import fieldStyles from "./Select.module.css";
import styles from "./Input.module.css";

// 输入框（S0.3 五态：placeholder / filled / focus / error / disabled）。
// 盒外观与下拉选择器共用同一套 .field 样式，保证全站输入控件长得一样。

interface InputProps {
  value: string;
  onChange: (value: string) => void;
  placeholder?: string;
  disabled?: boolean;
  error?: string | null;
  /** Extra class for the error text line (a page overriding the shared error style). */
  errorClassName?: string;
  /** Prefix rendered before the error text; defaults to "✕". Pass "" for no prefix. */
  errorPrefix?: string;
  /** 输入类型（缺省 text；S3.1 凭证框用 password 掩码）。 */
  type?: string;
  className?: string;
  style?: React.CSSProperties;
  ariaLabel?: string;
  /** 键盘事件透传（提交制输入用 Enter 提交，Issue #165）。 */
  onKeyDown?: (event: React.KeyboardEvent<HTMLInputElement>) => void;
  onBlur?: () => void;
}

export const Input = forwardRef<HTMLInputElement, InputProps>(function Input(
  { value, onChange, placeholder, disabled = false, error = null, errorClassName, errorPrefix, type = "text", className, style, ariaLabel, onKeyDown, onBlur },
  ref,
) {
  const fieldClasses = [
    fieldStyles.field,
    error ? fieldStyles.error : "",
    disabled ? fieldStyles.disabled : "",
    className ?? "",
  ]
    .filter(Boolean)
    .join(" ");

  return (
    <div style={style}>
      <div className={fieldClasses}>
        <input
          ref={ref}
          type={type}
          className={fieldStyles.value}
          style={{ background: "transparent", border: "none", outline: "none", padding: 0, font: "inherit", color: "inherit" }}
          value={value}
          disabled={disabled}
          placeholder={placeholder}
          aria-label={ariaLabel}
          aria-invalid={error !== null}
          onChange={(event) => onChange(event.target.value)}
          onKeyDown={onKeyDown}
          onBlur={onBlur}
        />
      </div>
      {error && (
        <div className={`${styles.errorText} ${errorClassName ?? ""}`} role="alert">
          {errorPrefix === undefined ? `✕ ${error}` : errorPrefix ? `${errorPrefix} ${error}` : error}
        </div>
      )}
    </div>
  );
});
