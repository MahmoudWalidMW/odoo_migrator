import { Button, ProgressBar, Tag } from "@carbon/react"
import { Link } from "react-router-dom"
import { api } from "./api"
import { useApp } from "./context"
import { Panel } from "./ui"
import { Settings } from "./Settings"
import { Operation } from "./Operations"
import { Reports } from "./Reports"

const titles = [
  "Configure",
  "Doctor",
  "Target Index",
  "Scan",
  "Review & Fix",
  "Validate",
  "Final Report",
]

const descriptions = [
  "Review target Odoo versions and source addon directories.",
  "Check local Python environment and dependency readiness.",
  "Build or verify upstream Odoo symbol definitions index.",
  "Run full static analysis across your custom addons.",
  "Inspect diffs and apply validated mechanical fixes.",
  "Verify syntax, imports, and check migration idempotence.",
  "Audit final migration diffs and review remaining blockers.",
]

export function Workflow() {
  const { project, error, refresh } = useApp()
  const step = project.workflow?.step || 0

  async function move(next: number, skip = false) {
    try {
      await api(`/projects/${project.id}/workflow`, { step: next, skip_fix: skip }, "PUT")
      await refresh()
    } catch (e) {
      error(e)
    }
  }

  const progressPercent = Math.min(100, Math.round(((step + 1) / (titles.length + 1)) * 100))

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "1rem" }}>
      {/* Workflow Navigation Header */}
      <Panel
        title="Guided Migration Pipeline"
        subtitle={`Stage ${Math.min(step + 1, titles.length)} of ${titles.length}`}
        badge={
          <Tag
            type={step >= 7 ? "green" : "cool-gray"}
            size="sm"
            style={{ margin: 0 }}
          >
            {step >= 7 ? "Completed" : "In progress"}
          </Tag>
        }
        actions={
          <div style={{ display: "flex", gap: "0.5rem" }}>
            <Button
              size="sm"
              kind="ghost"
              disabled={step === 0}
              onClick={() => void move(step - 1)}
            >
              Back
            </Button>
            {step === 4 && (
              <Button size="sm" kind="ghost" onClick={() => void move(5, true)}>
                Skip applying fixes
              </Button>
            )}
            <Button
              size="sm"
              kind="primary"
              disabled={step === 7}
              onClick={() => void move(step + 1)}
            >
              Next
            </Button>
          </div>
        }
      >
        {/* Step Progression Bar / Pipeline */}
        <div>
          <div style={{ marginBottom: "0.75rem" }}>
            <ProgressBar
              label="Workflow progress"
              hideLabel
              value={progressPercent}
              size="small"
            />
          </div>

          {/* Stepper Pipeline Grid */}
          <div
            style={{
              display: "grid",
              gridTemplateColumns: "repeat(auto-fit, minmax(130px, 1fr))",
              gap: "0.5rem",
            }}
          >
            {titles.map((title, index) => {
              const isCurrent = step === index
              const isPast = step > index

              return (
                <div
                  key={title}
                  style={{
                    padding: "0.625rem 0.75rem",
                    border: `1px solid ${
                      isCurrent
                        ? "var(--cds-interactive-01)"
                        : "var(--cds-border-subtle-01)"
                    }`,
                    backgroundColor: isCurrent
                      ? "var(--cds-layer-accent-01)"
                      : isPast
                      ? "var(--cds-layer-01)"
                      : "var(--cds-background)",
                    cursor: index <= step ? "pointer" : "default",
                    transition: "all 0.15s ease",
                  }}
                  onClick={() => {
                    if (index < step) void move(index)
                  }}
                >
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "0.25rem" }}>
                    <span
                      style={{
                        fontSize: "0.75rem",
                        fontFamily: "var(--app-font-mono)",
                        color: "var(--cds-text-secondary)",
                        fontWeight: "bold",
                      }}
                    >
                      0{index + 1}
                    </span>
                    <span
                      style={{
                        width: "6px",
                        height: "6px",
                        borderRadius: "50%",
                        backgroundColor: isCurrent
                          ? "var(--cds-interactive-01)"
                          : isPast
                          ? "var(--cds-support-success)"
                          : "var(--cds-border-subtle-01)",
                        display: "inline-block",
                      }}
                    />
                  </div>
                  <div
                    style={{
                      fontSize: "0.8125rem",
                      fontWeight: isCurrent ? 600 : 500,
                      color: isCurrent || isPast ? "var(--cds-text-primary)" : "var(--cds-text-secondary)",
                      overflow: "hidden",
                      textOverflow: "ellipsis",
                      whiteSpace: "nowrap",
                    }}
                  >
                    {title}
                  </div>
                </div>
              )
            })}
          </div>
        </div>

        {/* Current Stage Summary Banner */}
        <div
          style={{
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            padding: "0.75rem 1rem",
            backgroundColor: "var(--cds-layer-accent-01)",
            border: "1px solid var(--cds-border-subtle-01)",
            flexWrap: "wrap",
            gap: "0.5rem",
          }}
        >
          <div>
            <div style={{ fontSize: "0.8125rem", fontWeight: 600, color: "var(--cds-text-primary)" }}>
              Current stage: {step < 7 ? titles[step] : "Review complete"}
            </div>
            <div style={{ fontSize: "0.75rem", color: "var(--cds-text-secondary)" }}>
              {step < 7
                ? descriptions[step]
                : "All automated migration checks, fixes, and validation passes have been audited."}
            </div>
          </div>
        </div>
      </Panel>

      {/* Stage Views */}
      {step === 0 && <Settings />}

      {step >= 1 && step <= 6 && (
        <Operation
          key={step}
          command={["", "doctor", "index", "scan", "fix", "validate", "scan"][step]}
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
          <div style={{ display: "flex", flexDirection: "column", gap: "0.75rem" }}>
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
