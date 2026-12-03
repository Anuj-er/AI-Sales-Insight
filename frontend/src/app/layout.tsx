import type { Metadata } from "next";
import { Geist, Geist_Mono } from "next/font/google";
import "./globals.css";

const geistSans = Geist({
  variable: "--font-geist-sans",
  subsets: ["latin"],
});

const geistMono = Geist_Mono({
  variable: "--font-geist-mono",
  subsets: ["latin"],
});

const title = "Sales Insight Automator";
const description = "Turn a CSV or Excel sales file into a report with revenue trends, product rankings, and an AI executive summary. Download the report or receive it by email.";
const logo = { url: "/logo.png", width: 640, height: 640, alt: "Sales Insight Automator logo" };

export const metadata: Metadata = {
  metadataBase: new URL("https://ai-sales-in.vercel.app"),
  title,
  description,
  alternates: { canonical: "/" },
  icons: { apple: "/logo.png" },
  openGraph: { type: "website", url: "/", siteName: title, title, description, images: [logo] },
  twitter: { card: "summary", title, description, images: [logo] },
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <body
        className={`${geistSans.variable} ${geistMono.variable} antialiased`}
      >
        {children}
      </body>
    </html>
  );
}
