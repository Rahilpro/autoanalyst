import type { Metadata } from "next";
import { ThemeProvider } from "@/components/ThemeProvider";
import "./globals.css";

export const metadata: Metadata = {
  title: { default: "AutoAnalyst — Your data. Clearer decisions.", template: "%s | AutoAnalyst" },
  description: "Upload a dataset, discover patterns, explore insights, and turn raw information into decisions you can trust.",
  applicationName: "AutoAnalyst",
  keywords: ["data analysis", "data visualization", "analytics", "CSV analysis"],
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en" data-theme="light">
      <body><ThemeProvider>{children}</ThemeProvider></body>
    </html>
  );
}
