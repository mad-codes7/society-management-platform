import ts from "typescript-eslint";
import next from "@next/eslint-plugin-next";
export default [
  { ignores: [".next/**", "next-env.d.ts"] },
  ...ts.configs.recommended,
  { plugins: { "@next/next": next }, rules: next.configs.recommended.rules },
];
