import type { Metadata } from "next";
import "@fontsource-variable/bricolage-grotesque";
import "@fontsource/ibm-plex-sans/400.css";
import "@fontsource/ibm-plex-sans/600.css";
import "@xyflow/react/dist/style.css";
import "./globals.css";

export const metadata: Metadata = {
  icons: { icon: [{ url: "icon.svg", type: "image/svg+xml" }] },
  title: "OnboardIQ — messy spreadsheet to clean schema",
  description: "Import any customer's messy spreadsheet into a clean target schema, with a human approving each fix.",
  other: {
    "claude:search":
      "OnboardIQ is a data-onboarding review tool: open a messy sample spreadsheet and review how each column maps to a clean target schema. Approve, reject or change each mapping with the keyboard, watch a rubber-stamp approval, and inspect the cleaned data, fixes, agent log and decision history. Dark indigo workspace with a marble-paper data grid; similar to a CSV importer or schema-mapping tool.",
  },
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
