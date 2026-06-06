import type { Metadata } from "next";
import { Geist, Geist_Mono } from "next/font/google";
import { Providers } from "@/components/Providers";
import { Nav } from "@/components/Nav";
import "./globals.css";

const geistSans = Geist({ variable: "--font-geist-sans", subsets: ["latin"] });
const geistMono = Geist_Mono({ variable: "--font-geist-mono", subsets: ["latin"] });

export const metadata: Metadata = {
  title: "Feynman · Digital Twin",
  description: "A digital twin of Richard Feynman, grounded in his lectures, books, and interviews.",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en" className={`${geistSans.variable} ${geistMono.variable} h-full antialiased dark`}>
      <body className="h-full overflow-hidden flex flex-col bg-zinc-950 text-zinc-100">
        <Providers>
          <Nav />
          <main className="flex-1 flex flex-col min-h-0 overflow-y-auto">{children}</main>
        </Providers>
      </body>
    </html>
  );
}
