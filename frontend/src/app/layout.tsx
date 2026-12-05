import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Sutra — Code Truth & Live Ops",
  description: "Voice-Powered Enterprise Knowledge & Decision Agent",
  manifest: "/manifest.json",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <body className="min-h-screen bg-slate-950 text-slate-100 antialiased">
        {children}
      </body>
    </html>
  );
}
