import type { Run } from "./api"

export function migrationLabel(project?: { migration?: { from_version: number; to_version: number } }) {
  const migration = project?.migration
  return migration ? `v${migration.from_version} → v${migration.to_version}` : "Version not configured"
}

export type RunOutcome = {
  label: string
  tone: "success" | "warning" | "danger" | "neutral"
  explanation: string
}

export function runOutcome(run?: Pick<Run, "state" | "exit_code" | "command">): RunOutcome {
  if (!run) return { label: "Not run", tone: "neutral", explanation: "This operation has not run for the selected project." }
  if (["queued", "running"].includes(run.state)) return { label: run.state === "queued" ? "Queued" : "Running", tone: "warning", explanation: "The local engine is processing this operation." }
  if (run.state === "failed" || [3, 4].includes(run.exit_code ?? -1)) return { label: "Execution failed", tone: "danger", explanation: "The engine could not complete this operation. Review the execution details for diagnostics." }
  if (run.command === "scan" && run.exit_code === 2) return { label: "Finished · blockers found", tone: "danger", explanation: "Analysis completed, but the configured threshold was reached by migration findings." }
  if (run.exit_code && run.exit_code > 0) return { label: `Finished · exit ${run.exit_code}`, tone: "warning", explanation: "The operation finished with a non-zero result. Review the report before continuing." }
  if (run.state === "completed") return { label: "Finished", tone: "success", explanation: "The operation completed successfully." }
  return { label: run.state.replaceAll("_", " "), tone: "neutral", explanation: "Review the operation details for its current result." }
}

export function toneTag(tone: RunOutcome["tone"]) {
  return tone === "danger" ? "red" : tone === "warning" ? "warm-gray" : tone === "success" ? "green" : "cool-gray"
}
