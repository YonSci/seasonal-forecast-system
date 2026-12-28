import { Inter, Noto_Sans_Ethiopic } from "next/font/google";

// Self-hosted through the Next.js font loader (methodology, Landing page design requirements).
export const inter = Inter({ subsets: ["latin"], variable: "--font-inter" });

// For Amharic and Tigrinya. Not preloaded: only those pages use it.
export const notoEthiopic = Noto_Sans_Ethiopic({
  subsets: ["ethiopic"],
  variable: "--font-noto-ethiopic",
  preload: false,
});
