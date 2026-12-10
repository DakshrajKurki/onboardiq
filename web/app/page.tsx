"use client";

import { useState } from "react";
import Landing from "@/components/Landing";
import Workspace from "@/components/Workspace";
import type { SessionState } from "@/lib/api";

export default function Home() {
  const [session, setSession] = useState<SessionState | null>(null);
  return session ? (
    <Workspace initial={session} onClose={() => setSession(null)} />
  ) : (
    <Landing onStart={setSession} />
  );
}
