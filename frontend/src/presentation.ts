import type { Run } from "./api"

export type RunOutcome = {
  label: string
  tone: "success" | "warning" | "danger" | "neutral"
  explanation: string
}

export function runOutcome(run?: Pick<Run, "state" | "exit_code" | "command" | "rolled_back">): RunOutcome {
  if (!run) return { label: "Not run", tone: "neutral", explanation: "This operation has not run for the selected project." }
  if (run.state === "cancelled") return { label: "Cancelled", tone: "neutral", explanation: "This operation was cancelled by the user." }
  if (run.state === "interrupted") return { label: "Interrupted", tone: "warning", explanation: "The operation was interrupted before completion." }
  if (["queued", "running"].includes(run.state)) return { label: run.state === "queued" ? "Queued" : "Running", tone: "warning", explanation: "The local engine is processing this operation." }
  if (run.state === "failed" || [3, 4].includes(run.exit_code ?? -1)) return { label: "Execution failed", tone: "danger", explanation: "The engine could not complete this operation. Review the execution details for diagnostics." }
  if (run.command === "scan" && run.exit_code === 2) return { label: "Finished · blockers found", tone: "danger", explanation: "Analysis completed, but the configured threshold was reached by migration issues." }
  if (run.exit_code && run.exit_code > 0) return { label: `Finished · exit ${run.exit_code}`, tone: "warning", explanation: "The operation finished with a non-zero result. Review the report before continuing." }
  if (run.rolled_back) return { label: "Rolled back", tone: "neutral", explanation: "Changes from this fix run were restored to their pre-fix state." }
  if (run.state === "completed") return { label: "Finished", tone: "success", explanation: "The operation completed successfully." }
  return { label: run.state.replaceAll("_", " "), tone: "neutral", explanation: "Review the operation details for its current result." }
}

export function toneTag(tone: RunOutcome["tone"]) {
  return tone === "danger" ? "red" : tone === "warning" ? "warm-gray" : tone === "success" ? "green" : "cool-gray"
}

export function runIdentifier(
  run: Pick<Run, "id" | "project_name" | "run_number">,
  projectName?: string,
  allRuns?: Pick<Run, "id">[],
): string {
  const name = run.project_name || projectName || "project"
  let num: string
  if (run.run_number !== undefined) {
    num = `#${run.run_number}`
  } else if (allRuns && allRuns.length > 0) {
    const idx = allRuns.findIndex((x) => x.id === run.id)
    num = idx >= 0 ? `#${allRuns.length - idx}` : `#${run.id.slice(0, 6)}`
  } else {
    num = `#${run.id.slice(0, 6)}`
  }
  return `${name} ${num}`
}

export function formatRunLabel(
  run: Pick<Run, "id" | "project_name" | "run_number" | "created_at" | "command" | "state">,
  projectName?: string,
  suffix?: string,
  allRuns?: Pick<Run, "id">[],
): string {
  const idPart = runIdentifier(run, projectName, allRuns)
  const datePart = new Date(run.created_at).toLocaleString()
  return suffix ? `${idPart} · ${datePart} · ${suffix}` : `${idPart} · ${datePart}`
}
