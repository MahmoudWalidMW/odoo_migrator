import { useEffect, useState } from "react"
import { Button, ProgressIndicator, ProgressStep, Tag } from "@carbon/react"
import { Link } from "react-router-dom"
import { ArrowLeft, ArrowRight, Clean, Renew } from "@carbon/icons-react"
import { api } from "./api"
import { useApp } from "./context"
import { ActionBanner, PageHeader, Panel } from "./ui"
import { Settings } from "./Settings"
import { Operation } from "./Operations"
import { Reports } from "./Reports"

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
  const step = project.workflow?.step || 0
  const operationRunning = runs.some((run) => run.state === "queued" || run.state === "running")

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
          target.community_path,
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
  const stageComplete = step === 0
    ? settingsReady
    : step >= 7 || currentRun?.state === "completed"
  const nextDisabled = step === 7 || operationRunning || !stageComplete

  return (
    <div className="workflow-page" style={{ display: "flex", flexDirection: "column", gap: "1.25rem" }}>
      {/* Page Header */}
      <PageHeader
        title="Guided Migration Pipeline"
        subtitle={
          <span>
            Stage {Math.min(step + 1, titles.length)} of {titles.length}: <strong>{step < 7 ? titles[step] : "Review Complete"}</strong> — {step < 7 ? descriptions[step] : "All migration stages have been audited."}
          </span>
        }
        tags={
          <Tag type={isComplete ? "green" : "blue"} size="sm">
            {isComplete ? "Pipeline Finished" : `In Progress · Stage ${step + 1}`}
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
            onClick={() => void move(step + 1)}
          >
            Next
          </Button>
        </div>
      </div>

      {/* Stage Context Callout */}
      <ActionBanner
        kind={step === 4 ? "warning" : step === 6 ? "info" : "info"}
        title={`Stage ${Math.min(step + 1, titles.length)}: ${step < 7 ? titles[step] : "Audit Complete"}`}
        description={
          step < 7
            ? `${descriptions[step]} Follow the task below. Raw commands, event logs, and full JSON are available under Execution Details.`
            : "All automated migration checks, fixes, and validation passes have been reviewed. Save reports and inspect remaining blockers."
        }
      />

      {/* 3. Stage Content Areas */}
      {step === 0 && <Settings embedded />}

      {step >= 1 && step <= 6 && (
        <Operation
          key={step}
          command={["", "index", "doctor", "scan", "fix", "validate", "scan"][step]}
          workflowStep={step}
          title={step === 6 ? "Final scan after review" : undefined}
        />
      )}

      {step === 6 && <Reports />}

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
            <p style={{ margin: 0, fontSize: "0.875rem", color: "var(--cds-text-primary)", lineHeight: 1.5 }}>
              Your migration run reports are saved. Note that remaining blockers and validation findings
              still require manual developer attention; automated migration is not a guarantee of Odoo
              runtime compatibility.
            </p>
            <div style={{ display: "flex", gap: "0.75rem", paddingTop: "0.5rem" }}>
              <Link to="/reports" className="cds--btn cds--btn--md cds--btn--primary" style={{ textDecoration: "none" }}>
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
