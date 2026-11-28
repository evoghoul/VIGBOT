"use client";

import React, { useEffect, useState } from "react";
import { Loader2, Server } from "lucide-react";
import { apiClient } from "@/lib/api-client";

export function ServerWarmupBanner() {
  const [waking, setWaking] = useState(false);

  useEffect(() => {
    const unsub = apiClient.subscribeServerWake(setWaking);
    apiClient.warmUp().catch(() => {});
    return unsub;
  }, []);

  if (!waking) return null;

  return (
    <div
      role="status"
      aria-live="polite"
      className="fixed bottom-4 left-4 z-50 flex items-center gap-2.5 rounded-xl border border-amber-200 bg-amber-50/95 px-3.5 py-2.5 text-xs font-medium text-amber-900 shadow-lg backdrop-blur-sm dark:border-amber-800 dark:bg-amber-950/90 dark:text-amber-100"
    >
      <Loader2 className="h-4 w-4 animate-spin text-amber-600 dark:text-amber-400" />
      <Server className="h-3.5 w-3.5 shrink-0 opacity-75" />
      <span>Campus backend is waking up from idle sleep… retrying automatically</span>
    </div>
  );
}
