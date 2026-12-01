import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Little Learning 2.0",
  description: "Cryptocurrency market intelligence terminal",
  robots: { index: false, follow: false },
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className="h-full antialiased">
      <body className="min-h-full flex flex-col">{children}</body>
    </html>
  );
}
