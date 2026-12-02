import { useEffect, useState } from "react"
import { Link, useLocation } from "react-router-dom"
import { CheckmarkFilled, CircleDash, RadioButton } from "./icons"
import { api, type Run } from "./api"
import { useApp } from "./context"

export function PipelineBar() {
  const { project, runs } = useApp()
  const location = useLocation()
  const [scanMeta, setScanMeta] = useState<{
    runId: string
    totalActive: number
    blockers: number
    safeAuto: number
  } | null>(null)

  const latestScan = runs.find((r) => r.command === "scan" && r.state === "completed")
  const latestFixApplied = runs.find(
    (r) => r.command === "fix" && Boolean(r.options?.safe) && !r.rolled_back && r.state === "completed",
  )

  useEffect(() => {
    if (!latestScan) {
      setScanMeta(null)
      return
    }
    let live = true
    void api<Run>(`/runs/${latestScan.id}`)
      .then((r) => {
        if (!live) return
        const report = r.result?.report
        if (!report) return
        const active = (report.findings || []).filter((f: any) => f.status !== "waived")
        const totalActive = report.summary?.total_active ?? active.length
        const blockers = report.summary?.confirmed_blockers ?? 0
        const safeAuto = active.filter((f: any) => f.fix_policy === "safe_auto").length
        setScanMeta({ runId: latestScan.id, totalActive, blockers, safeAuto })
      })
      .catch(() => {})
    return () => {
      live = false
    }
  }, [latestScan?.id, project.id])

  const scanDone = Boolean(latestScan)
  const fixAppliedAfterScan = Boolean(
    latestFixApplied &&
      (!latestScan || new Date(latestFixApplied.created_at) >= new Date(latestScan.created_at)),
  )
  const fixNotNeeded = Boolean(scanDone && scanMeta && (scanMeta.totalActive === 0 || scanMeta.safeAuto === 0))
  const fixDone = fixAppliedAfterScan || fixNotNeeded

  const stages = [
    {
      num: 1,
      label: "Scan",
      to: "/scan",
      done: scanDone,
      meta: !scanDone
        ? "Pending"
        : scanMeta
        ? scanMeta.totalActive === 0
          ? "Clean"
          : `${scanMeta.totalActive} active`
        : "Done",
    },
    {
      num: 2,
      label: "Preview & Fix",
      to: "/fixes",
      done: fixDone,
      meta: fixAppliedAfterScan
        ? "Applied"
        : fixNotNeeded
        ? "Not needed"
        : scanMeta?.safeAuto
        ? `${scanMeta.safeAuto} available`
        : "Pending",
    },
    {
      num: 3,
      label: "Reports",
      to: "/reports",
      done: fixDone,
      meta: scanDone ? "Ready" : "Pending",
    },
  ]

  // Only show the pipeline bar on core workflow pages
  const visibleRoutes = ["/", "/scan", "/fixes", "/reports"]
  if (!visibleRoutes.includes(location.pathname)) return null

  return (
    <nav className="pipeline-bar" aria-label="Upgrade progress">
      <div className="pipeline-bar-steps">
        {stages.map((st, idx) => {
          const isCurrent = location.pathname === st.to
          return (
            <div key={st.to} className="pipeline-bar-segment">
              {idx > 0 && (
                <span className={`pipeline-bar-connector ${stages[idx - 1].done ? "is-done" : ""}`} />
              )}
              <Link
                to={st.to}
                className={`pipeline-step-link ${isCurrent ? "is-current" : ""} ${st.done ? "is-done" : ""}`}
              >
                <span className="pipeline-step-icon" aria-hidden="true">
                  {st.done ? (
                    <CheckmarkFilled size={16} />
                  ) : isCurrent ? (
                    <RadioButton size={16} />
                  ) : (
                    <CircleDash size={16} />
                  )}
                </span>
                <span className="pipeline-step-label">
                  {st.num}. {st.label}
                </span>
                <span className="pipeline-step-meta">{st.meta}</span>
              </Link>
            </div>
          )
        })}
      </div>
    </nav>
  )
}
