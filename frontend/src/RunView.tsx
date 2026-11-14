import { useContext, useState } from "react"
import { Accordion, AccordionItem, Button, CodeSnippet, ProgressBar, Tag } from "@carbon/react"
import { Copy, Download } from "@carbon/icons-react"
import { type Run, type Data, pretty } from "./api"
import { Context } from "./context"
import { ActionBanner, DataTable, Panel, SectionHeader, Status } from "./ui"
import { Findings } from "./Findings"
import { DiffView } from "./DiffView"
import { runIdentifier, runOutcome } from "./presentation"

function shellQuote(value: string) {
  return "'" + value.replaceAll("'", "'\\''") + "'"
}

export function RunView({ run, rules, embedded = false }: { run: Run; rules: Data[]; embedded?: boolean }) {
  const app = useContext(Context)
  const result = run.result
  const [copied, setCopied] = useState(false)

  const seconds = run.started_at
    ? Math.max(
        0,
        Math.floor(
          (new Date(run.finished_at || Date.now()).getTime() -
            new Date(run.started_at).getTime()) /
            1000,
        ),
      )
    : 0

  const copyCommand = () => {
    const full = "cd " + shellQuote(run.cwd) + "\n" + run.command_text
    void navigator.clipboard.writeText(full)
    setCopied(true)
    setTimeout(() => setCopied(false), 2000)
  }

  const accounting = result?.summary || result?.accounting
  const isThresholdBlocked = run.command === "scan" && run.exit_code === 2 && Boolean(result?.report?.findings?.length)
  const isExecutionFailed = run.state === "failed" || (run.exit_code !== undefined && run.exit_code !== 0 && !isThresholdBlocked)
  const isExecutionClean = run.state === "completed" && run.exit_code === 0
  const outcome = runOutcome(run)
  const metrics = accounting
    ? Object.entries(accounting).filter(([, value]) => typeof value !== "object")
    : []
  const checks = result?.checks || []
  const passedChecks = checks.filter((check: Data) => check.passed).length
  const fileProgress = run.progress && run.progress.total > 0
    ? Math.min(100, Math.round((run.progress.processed / run.progress.total) * 100))
    : 0
  const fixMetricLabels: Record<string, string> = {
    findings_detected: "Findings found",
    patches_proposed: "Safe fixes available",
    patches_applied: "Fixes applied",
    patches_validated: "Fixes validated",
    patches_rejected: "Fixes rejected",
    skipped_candidates: "Fixes skipped",
    files_modified_count: "Files changed",
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "0.75rem" }}>
      {run.command === "fix" && run.state === "running" && run.progress && (
        <div className="fix-running-progress">
          <div className="fix-running-progress__heading">
            <strong>{run.progress.phase || "Applying fixes"}</strong>
            <span>{run.progress.processed} / {run.progress.total} files</span>
          </div>
          <ProgressBar
            label="Files processed"
            hideLabel
            value={fileProgress}
            max={100}
            status="active"
            size="small"
          />
        </div>
      )}
      {/* 1. UNDERSTAND LAYER: Compact Execution Outcome */}
      {isExecutionFailed ? (
        <ActionBanner
          kind="error"
          title="Operation Execution Failed"
          description={result?.error || `Command exited with non-zero status code ${run.exit_code}. Review technical logs below.`}
        />
      ) : !embedded && isThresholdBlocked ? (
        <div className="run-status-strip is-error">
          <strong>Scan completed with confirmed blockers</strong>
          <span>Exit code 2 — breaking changes detected. Inspect findings below.</span>
        </div>
      ) : !embedded && isExecutionClean ? (
        <div className="run-status-strip is-success">
          <strong>{run.command.toUpperCase()} completed</strong>
          <span>
            {run.command === "validate"
              ? "Static syntax & manifest checks passed (resolve scan blockers for runtime compatibility)."
              : run.command === "fix" && run.applied
              ? "Reviewed mechanical codemods applied."
              : `Finished in ${seconds}s without errors.`}
          </span>
        </div>
      ) : null}

      {/* Main Execution Card */}
      {(() => {
        const inner = (
          <>
        {/* Run Metadata Strip */}
        <div
          style={{
            display: "flex",
            flexWrap: "wrap",
            gap: "1rem",
            alignItems: "center",
            paddingBottom: "0.75rem",
            borderBottom: "1px solid var(--cds-border-subtle)",
          }}
        >
          <div style={{ display: "flex", gap: "0.5rem", alignItems: "center" }}>
            <span style={{ fontSize: "0.75rem", color: "var(--cds-text-secondary)" }}>Run:</span>
            <Tag type="cool-gray" size="sm" style={{ margin: 0, fontFamily: "var(--app-font-mono)" }}>
              {runIdentifier(run, app?.project?.name, app?.runs)}
            </Tag>
          </div>

          <div style={{ display: "flex", gap: "0.5rem", alignItems: "center" }}>
            <span style={{ fontSize: "0.75rem", color: "var(--cds-text-secondary)" }}>Started:</span>
            <span style={{ fontSize: "0.8125rem", color: "var(--cds-text-primary)" }}>
              {new Date(run.created_at).toLocaleString()}
            </span>
          </div>

          <div style={{ display: "flex", gap: "0.5rem", alignItems: "center" }}>
            <span style={{ fontSize: "0.75rem", color: "var(--cds-text-secondary)" }}>Outcome:</span>
            <Tag
              type={outcome.tone === "success" ? "green" : outcome.tone === "danger" ? "red" : outcome.tone === "warning" ? "warm-gray" : "cool-gray"}
              size="sm"
              style={{ margin: 0 }}
            >
              {run.exit_code !== undefined ? `Finished with exit code ${run.exit_code}` : outcome.label}
            </Tag>
          </div>

          <div style={{ display: "flex", gap: "0.5rem", alignItems: "center" }}>
            <span style={{ fontSize: "0.75rem", color: "var(--cds-text-secondary)" }}>Duration:</span>
            <span style={{ fontSize: "0.8125rem", fontFamily: "var(--app-font-mono)", fontWeight: 600, color: "var(--cds-text-primary)" }}>
              {seconds}s
            </span>
          </div>

          <div style={{ display: "flex", gap: "0.5rem", alignItems: "center", minWidth: 0, flex: 1 }}>
            <span style={{ fontSize: "0.75rem", color: "var(--cds-text-secondary)", flexShrink: 0 }}>Folder:</span>
            <span
              style={{
                fontSize: "0.8125rem",
                fontFamily: "var(--app-font-mono)",
                color: "var(--cds-text-secondary)",
                overflow: "hidden",
                textOverflow: "ellipsis",
                whiteSpace: "nowrap",
              }}
              title={run.cwd}
            >
              {run.cwd}
            </span>
          </div>
        </div>

        {/* High-level Operation Metrics */}
        {accounting && (
          <div>
            <SectionHeader
              title={run.command === "fix" ? "Fix summary" : "Operation Metrics"}
              description={run.command === "fix"
                ? "The scan found the issues; this summary shows which safe fixes are available and what happened to them."
                : "Summary of analysis counts, accounting, or patches generated by this execution."}
            />
            <div className="run-metrics-grid">
              {metrics.map(([key, value]) => {
                const text = String(value)
                const isPath = text.includes("/") || text.includes("\\")
                const display = isPath ? text.split(/[\\/]/).pop() || text : text
                const tone = key.includes("blocker") || key.includes("error") || key.includes("failed")
                  ? "danger"
                  : key.includes("applied") || key.includes("passed") || key.includes("safe")
                  ? "success"
                  : "neutral"
                const label = run.command === "fix" ? fixMetricLabels[key] || key.replaceAll("_", " ") : key.replaceAll("_", " ")
                return <div className={`run-metric-card run-metric-card--${tone} ${isPath ? "run-metric-card--path" : ""}`} key={key} title={isPath ? text : undefined}><span className="run-metric-label">{label}</span><strong>{display}</strong>{isPath && <code>{text}</code>}</div>
              })}
            </div>
          </div>
        )}

        {/* Result Checks Table (Doctor / Validate) */}
        {result?.checks && (
          <div>
            <SectionHeader
              title="Health Checks & Diagnostics"
              description="Detailed evaluation of environment dependencies and configuration."
            />
            <div className="health-check-summary">
              <div><strong>{passedChecks}</strong><span>passed</span></div>
              <div><strong>{checks.length - passedChecks}</strong><span>need attention</span></div>
              <p>All checks are shown below with their message and supporting detail.</p>
            </div>
            <DataTable
              rows={result.checks.map((c: Data) => ({
                ...c,
                status: c.passed ? "Pass" : "Fail",
              }))}
              columns={[
                ["name", "Check"],
                ["status", "Status"],
                ["message", "Message"],
                ["details", "Details"],
              ]}
            />
          </div>
        )}

        {/* Issues Table (Validate) */}
        {result?.issues && (
          <div>
            <SectionHeader
              title="Detected Issues"
              description="Structural errors, syntax failures, or manifest inconsistencies."
            />
            <DataTable
              rows={result.issues}
              columns={[
                ["category", "Category"],
                ["file_path", "File"],
                ["line", "Line"],
                ["message", "Message"],
              ]}
            />
          </div>
        )}

        {/* 3. INVESTIGATE LAYER: Full CLI command, Execution Timeline, Raw Output (Accessible on Demand) */}
        <div>
          <Accordion className="wb-investigate-accordion">
            <AccordionItem title={`Execution Details & Diagnostics (${run.events.length} timeline events)`}>
              <div style={{ display: "flex", flexDirection: "column", gap: "1rem", paddingTop: "0.5rem" }}>
                {/* Command Snippet */}
                <div>
                  <div style={{ fontSize: "0.75rem", fontWeight: 600, color: "var(--cds-text-secondary)", marginBottom: "0.25rem" }}>
                    Exact CLI Invocation
                  </div>
                  <CodeSnippet type="multi" feedback="Copied to clipboard">
                    {`cd ${shellQuote(run.cwd)}\n${run.command_text}`}
                  </CodeSnippet>
                </div>

                {/* Timeline Events */}
                {run.events.length > 0 && (
                  <div>
                    <div style={{ fontSize: "0.75rem", fontWeight: 600, color: "var(--cds-text-secondary)", marginBottom: "0.35rem" }}>
                      Process Event Timeline
                    </div>
                    <div
                      style={{
                        display: "flex",
                        flexDirection: "column",
                        gap: "0.25rem",
                        maxHeight: "14rem",
                        overflowY: "auto",
                        padding: "0.625rem",
                        backgroundColor: "var(--cds-layer-accent-01)",
                        border: "1px solid var(--cds-border-subtle-01)",
                      }}
                    >
                      {run.events.map((event, i) => (
                        <div key={i} style={{ display: "flex", gap: "0.75rem", fontSize: "0.75rem", fontFamily: "var(--app-font-mono)", alignItems: "flex-start" }}>
                          <span style={{ color: "var(--cds-text-secondary)", width: "5rem", flexShrink: 0 }}>
                            {new Date(event.at).toLocaleTimeString()}
                          </span>
                          <span style={{ color: "var(--cds-text-primary)", wordBreak: "break-word" }}>
                            {event.message.startsWith("Finished with exit code") ? `Process completed (code ${run.exit_code})` : event.message}
                          </span>
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                {/* Raw Diagnostics */}
                {result?.diagnostics && result.diagnostics.length > 0 && (
                  <div>
                    <div style={{ fontSize: "0.75rem", fontWeight: 600, color: "var(--cds-text-secondary)", marginBottom: "0.25rem" }}>
                      Engine Diagnostics
                    </div>
                    <DataTable
                      rows={result.diagnostics}
                      columns={[
                        ["code", "Code"],
                        ["message", "Message"],
                      ]}
                    />
                  </div>
                )}

                {/* Rule Definition */}
                {result?.rule && (
                  <div>
                    <div style={{ fontSize: "0.75rem", fontWeight: 600, color: "var(--cds-text-secondary)", marginBottom: "0.25rem" }}>
                      Rule Definition Specification
                    </div>
                    <CodeSnippet type="multi">{pretty(result.rule)}</CodeSnippet>
                  </div>
                )}
              </div>
            </AccordionItem>
          </Accordion>
        </div>
          </>
        )
        if (result?.report) return null
        if (embedded) {
          return (
            <div className="run-embedded-body">
              <div className="run-embedded-meta">
                <div style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
                  <Status value={outcome.label} />
                  <span style={{ fontSize: "0.75rem", color: "var(--cds-text-secondary)" }}>
                    {outcome.label} · {seconds}s
                  </span>
                </div>
                <div style={{ display: "flex", alignItems: "center", gap: "0.375rem" }}>
                  <Button
                    size="sm"
                    kind="ghost"
                    className="run-embedded-action-btn"
                    onClick={copyCommand}
                  >
                    <Copy size={14} />
                    <span>{copied ? "Copied!" : "Copy CLI"}</span>
                  </Button>
                  {result && (
                    <a
                      href={`/api/v1/runs/${run.id}/download`}
                      download
                      className="cds--btn cds--btn--sm cds--btn--ghost run-embedded-action-btn"
                      style={{ textDecoration: "none" }}
                    >
                      <Download size={14} />
                      <span>JSON</span>
                    </a>
                  )}
                </div>
              </div>
              {inner}
            </div>
          )
        }
        return (
          <Panel
            title={`${run.command} results`}
            subtitle={`${outcome.label} · ${seconds}s`}
            badge={<Status value={outcome.label} />}
            actions={
              <div style={{ display: "flex", gap: "0.5rem" }}>
                <Button size="sm" kind="tertiary" onClick={copyCommand} renderIcon={Copy}>
                  {copied ? "Copied!" : "Copy CLI command"}
                </Button>
                {result && (
                  <a
                    href={`/api/v1/runs/${run.id}/download`}
                    download
                    className="cds--btn cds--btn--sm cds--btn--tertiary"
                    style={{ textDecoration: "none" }}
                  >
                    Download JSON
                  </a>
                )}
              </div>
            }
          >
            {inner}
          </Panel>
        )
      })()}

      {/* Embedded Report Findings */}
      {result?.report && (
        <>
          <Findings report={result.report} rules={rules} heading="scan results" embedded={embedded} />
          {result.report.diagnostics?.length > 0 && (
            <Panel title="Report Diagnostics">
              <DataTable
                rows={result.report.diagnostics}
                columns={[
                  ["code", "Code"],
                  ["message", "Message"],
                ]}
              />
            </Panel>
          )}
        </>
      )}

      {/* Embedded Diffs (PRESERVED GITHUB-STYLE DIFF COMPONENT) */}
      {result?.diffs && result.diffs.length > 0 && <DiffView items={result.diffs} />}
    </div>
  )
}
