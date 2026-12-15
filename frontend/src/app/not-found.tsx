import Link from "next/link";

export default function NotFound() {
  return (
    <main className="flex h-dvh flex-col items-center justify-center gap-5 px-6 text-center">
      <h1 className="display text-[34px] font-medium text-ink">Page not found</h1>
      <Link href="/" className="rounded-full bg-white px-5 py-2.5 text-[14px] text-[#0a1024]">
        Go to the forecast
      </Link>
    </main>
  );
}
