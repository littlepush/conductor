// ESLint 配置（方案 §4.2）：typescript-eslint 核心规则 + react-hooks 核心规则。
// 只检查 src/ 下的应用代码；visual/、scripts/ 是开发期脚本，不参与检查。
import js from "@eslint/js";
import reactHooks from "eslint-plugin-react-hooks";
import tseslint from "typescript-eslint";

export default tseslint.config(
  { ignores: ["node_modules", "dist", "visual", "scripts", "../src"] },
  js.configs.recommended,
  ...tseslint.configs.recommended,
  {
    files: ["src/**/*.{ts,tsx}"],
    plugins: {
      "react-hooks": reactHooks,
    },
    rules: {
      ...reactHooks.configs.flat.recommended.rules,
    },
  },
);
