import type { ReactNode } from "react";
import "./style.css";
export const metadata = {
  title: "Society | Administration",
  description: "Society management portal",
};
export default function Layout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
