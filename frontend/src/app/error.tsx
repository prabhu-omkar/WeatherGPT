"use client";

import { useEffect } from "react";

export default function ErrorPage({ error, reset }: { error: Error & { digest?: string }; reset: () => void }) {
  useEffect(() => console.error(error), [error]);
  return (
    <main className="flex h-dvh flex-col items-center justify-center gap-5 px-6 text-center">
      <h1 className="display text-[34px] font-medium text-ink">Something went wrong</h1>
      <p className="max-w-[36ch] text-[15px] text-ink-2">The page hit an unexpected problem. Trying again usually fixes it.</p>
      <button type="button" onClick={reset} className="rounded-full bg-white px-5 py-2.5 text-[14px] text-[#0a1024]">
        Try again
      </button>
    </main>
  );
}
