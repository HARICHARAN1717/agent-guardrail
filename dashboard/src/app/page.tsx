export default function Home() {
  return (
    <main className="flex min-h-screen flex-col items-center justify-center bg-zinc-50 px-6 text-center dark:bg-zinc-950">
      <div className="max-w-xl space-y-3">
        <h1 className="text-3xl font-semibold tracking-tight text-zinc-900 dark:text-zinc-50">
          AI Agent Guardrail — Admin Dashboard
        </h1>
        <p className="text-sm text-zinc-600 dark:text-zinc-400">
          Phase 0 skeleton initialized. Policy management and telemetry views will be added in upcoming phases.
        </p>
      </div>
    </main>
  );
}
