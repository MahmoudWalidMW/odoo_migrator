import { useEffect, useState } from "react"
import { Button, ProgressIndicator, ProgressStep, Tag } from "./ds"
import { Link } from "react-router-dom"
import { ArrowLeft, ArrowRight, Clean, Renew } from "./icons"
import { api } from "./api"
import { useApp } from "./context"
import { ActionBanner, PageHeader, Panel } from "./ui"
import { Settings } from "./Settings"
import { Operation } from "./Operations"

const titles = [
  "Configure",
  "Target Index",
  "Doctor",
  "Scan",
  "Review & Fix",
  "Validate",
  "Final Report",
]

const descriptions = [
  "Review target Odoo versions and source addon directories.",
  "Build or verify upstream Odoo symbol definitions index.",
  "Check local Python environment and dependency readiness.",
  "Run full static analysis across your custom addons.",
  "Inspect diffs and apply validated mechanical fixes.",
  "Verify syntax, imports, and check migration idempotence.",
  "Audit final migration diffs and review remaining blockers.",
]

export function Workflow() {
  const { project, error, refresh, runs } = useApp()
  const [settingsReady, setSettingsReady] = useState(false)
  const [scanSummary, setScanSummary] = useState<{ totalActive: number; safeAuto: number; waived: number } | null>(null)
  const step = project.workflow?.step || 0
  const operationRunning = runs.some((run) => run.state === "queued" || run.state === "running")
  const scanRunId = project.workflow?.runs?.["3"] || runs.find((run) => run.command === "scan" && run.state === "completed")?.id

  useEffect(() => {
    let live = true
    if (step !== 4 || !scanRunId) {
      setScanSummary(null)
      return () => { live = false }
    }
    void api<any>(`/runs/${scanRunId}`)
      .then((r) => {
        if (!live) return
        const report = r?.result?.report
        if (!report) {
          setScanSummary(null)
          return
        }
        const activeFindings = (report.findings || []).filter((f: any) => f.status !== "waived")
        const totalActive = report.summary?.total_active ?? activeFindings.length
        const safeAuto = activeFindings.filter((f: any) => f.fix_policy === "safe_auto").length
        const waived = report.summary?.total_waived ?? 0
        setScanSummary({ totalActive, safeAuto, waived })
      })
      .catch(() => {
        if (live) setScanSummary(null)
      })
    return () => { live = false }
  }, [step, scanRunId])

  useEffect(() => {
    let live = true
    setSettingsReady(false)
    void api<any>(`/projects/${project.id}/settings`)
      .then((data) => {
        if (!live) return
        const config = data.config || {}
        const migration = config.migration || {}
        const target = config.target || {}
        const projectConfig = config.project || {}
        setSettingsReady(Boolean(
          data.exists &&
          projectConfig.addons_paths?.length > 0 &&
          Number(migration.from_version) > 0 &&
          Number(migration.to_version) > Number(migration.from_version) &&
          (target.community_path || target.edition === "community"),
        ))
      })
      .catch(() => {
        if (live) setSettingsReady(false)
      })
    return () => { live = false }
  }, [project.id, step])

  async function move(next: number, skip = false) {
    try {
      await api(`/projects/${project.id}/workflow`, { step: next, skip_fix: skip }, "PUT")
      await refresh()
    } catch (e) {
      error(e)
    }
  }

  const isComplete = step >= 7
  const currentRunId = project.workflow?.runs?.[String(step)]
  const currentRun = currentRunId ? runs.find((run) => run.id === currentRunId) : undefined
  const noFixNeeded = step === 4 && scanSummary !== null && (scanSummary.totalActive === 0 || scanSummary.safeAuto === 0)
  const stageComplete = step === 0
    ? settingsReady
    : step >= 7 || currentRun?.state === "completed" || noFixNeeded
  const nextDisabled = step === 7 || operationRunning || !stageComplete

  return (
    <div className="workflow-page" style={{ display: "flex", flexDirection: "column", gap: "0.75rem" }}>
      {/* Page Header */}
      <PageHeader
        title="Guided Migration Pipeline"
        subtitle={
          <span>
            Stage {Math.min(step + 1, titles.length)} of {titles.length} · <strong>{step < 7 ? titles[step] : "Complete"}</strong>
          </span>
        }
        tags={
          <Tag type={isComplete ? "green" : "blue"} size="sm">
            {isComplete ? "Finished" : `Stage ${step + 1}`}
          </Tag>
        }
      />

      {/* Keep the stage route and navigation visible while the operation content scrolls. */}
      <div className="workflow-sticky-nav">
        <div className="wb-stepper-container">
          <ProgressIndicator currentIndex={Math.min(step, titles.length - 1)} spaceEqually>
            {titles.map((title, index) => {
              const isCurrent = step === index
              const isPast = step > index
              return (
                <ProgressStep
                  key={title}
                  label={title}
                  secondaryLabel={`Stage 0${index + 1}`}
                  description={descriptions[index]}
                  complete={isPast}
                  current={isCurrent}
                  disabled={index > step || operationRunning}
                  onClick={() => {
                    if (index <= step) void move(index)
                  }}
                />
              )
            })}
          </ProgressIndicator>
        </div>
        <div className="workflow-nav-actions">
          <Button
            size="sm"
            kind="ghost"
            disabled={step === 0 || operationRunning}
            onClick={() => void move(step - 1)}
          >
            Back
          </Button>
          {step === 4 && (
            <Button size="sm" kind="ghost" disabled={operationRunning} onClick={() => void move(5, true)}>
              Skip fixes
            </Button>
          )}
          <Button
            size="sm"
            kind="primary"
            disabled={nextDisabled}
            onClick={() => void move(step + 1, noFixNeeded)}
          >
            Next
          </Button>
        </div>
      </div>

      {/* 3. Stage Content Areas */}
      {step === 0 && <Settings embedded onSaved={() => setSettingsReady(true)} />}

      {step === 4 && noFixNeeded && scanSummary && (
        <ActionBanner
          kind="success"
          title={scanSummary.totalActive === 0 ? "No active issues to fix" : "No automatic fixes available"}
          description={
            scanSummary.totalActive === 0
              ? `Your latest scan found 0 active issues${scanSummary.waived ? ` (${scanSummary.waived} ignored)` : ""}. You can proceed directly to Validation.`
              : `Your latest scan has ${scanSummary.totalActive} active issue(s), none of which are eligible for automatic mechanical fixes. You can proceed directly to Validation.`
          }
          actionText="Continue to Validation →"
          onAction={() => void move(5, true)}
        />
      )}

      {step >= 1 && step <= 6 && (
        <Operation
          key={step}
          command={["", "index", "doctor", "scan", "fix", "validate", "scan"][step]}
          workflowStep={step}
          title={step === 6 ? "Final scan after review" : undefined}
        />
      )}

      {step === 6 && (
        <Panel
          title="Compare reports & deltas"
          subtitle="Audit before-and-after scan results"
          compact
          actions={
            <Link to="/reports" className="om--btn om--btn--sm om--btn--tertiary" style={{ textDecoration: "none" }}>
              Open Reports & Comparisons →
            </Link>
          }
        >
          <p style={{ margin: 0, fontSize: "0.8125rem", color: "var(--om-text-secondary)", lineHeight: 1.5 }}>
            Compare this final scan against your initial baseline scan to verify resolved blockers and inspect any remaining findings.
          </p>
        </Panel>
      )}

      {step === 7 && (
        <Panel
          title="Workflow review complete"
          badge={
            <Tag type="green" size="sm" style={{ margin: 0 }}>
              Passed
            </Tag>
          }
        >
          <div style={{ display: "flex", flexDirection: "column", gap: "0.875rem" }}>
            <p style={{ margin: 0, fontSize: "0.875rem", color: "var(--om-text-primary)", lineHeight: 1.5 }}>
              Your migration run reports are saved. Note that remaining blockers and validation findings
              still require manual developer attention; automated migration is not a guarantee of Odoo
              runtime compatibility.
            </p>
            <div style={{ display: "flex", gap: "0.75rem", paddingTop: "0.5rem" }}>
              <Link to="/reports" className="om--btn om--btn--md om--btn--primary" style={{ textDecoration: "none" }}>
                Review and compare reports
              </Link>
              <Button size="md" kind="tertiary" onClick={() => void move(0)}>
                Restart workflow pipeline
              </Button>
            </div>
          </div>
        </Panel>
      )}
    </div>
  )
}
