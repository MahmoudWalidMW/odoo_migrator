import { useContext, useEffect, useState } from "react"
import { Link } from "react-router-dom"
import { Accordion, AccordionItem, Button, Checkbox, CodeSnippet, Modal, ProgressBar, Tag } from "./ds"
import { Copy, Download, Reset } from "./icons"
import { api, type Run, type Data, pretty } from "./api"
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
  const [rollbackOpen, setRollbackOpen] = useState(false)
  const [forceRollback, setForceRollback] = useState(false)
  const [rollingBack, setRollingBack] = useState(false)
  const [rolledBackLocal, setRolledBackLocal] = useState(false)
  const [errorLogOpen, setErrorLogOpen] = useState(false)
  const [copiedErrors, setCopiedErrors] = useState(false)
  useEffect(() => {
    setRolledBackLocal(false)
    setRollbackOpen(false)
    setForceRollback(false)
    setErrorLogOpen(false)
    setCopiedErrors(false)
  }, [run.id])
  const isRolledBack = Boolean(run.rolled_back || rolledBackLocal)

  async function submitRollback() {
    setRollingBack(true)
    try {
      await api(`/runs/${run.id}/rollback`, { force: forceRollback })
      setRolledBackLocal(true)
      setRollbackOpen(false)
      await app?.refresh()
    } catch (e) {
      app?.error(e)
    } finally {
      setRollingBack(false)
    }
  }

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
  const failedItems: Data[] = Array.isArray(result?.results)
    ? result.results.filter(
        (r: Data) => r.status === "failed_validation" || r.status === "failed_write",
      )
    : []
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
  const report = result?.report
  const reportSummary = report?.summary
  const activeFindings = (report?.findings || []).filter((f: Data) => f.status !== "waived")
  const scanBlockers = activeFindings.filter((f: Data) => f.impact === "blocker").length
  const scanAutoFix = activeFindings.filter((f: Data) => f.fix_policy === "safe_auto").length
  const scanManual = Math.max(0, activeFindings.length - scanAutoFix)
  const scanMetricCards = run.command === "scan" && reportSummary
    ? [
        { key: "active", label: "Active issues", value: reportSummary.total_active ?? activeFindings.length, tone: activeFindings.length > 0 ? "danger" : "success" },
        { key: "blockers", label: "Blockers", value: scanBlockers, tone: scanBlockers > 0 ? "danger" : "neutral" },
        { key: "autofix", label: "Auto-fixable", value: scanAutoFix, tone: scanAutoFix > 0 ? "success" : "neutral" },
        { key: "manual", label: "Manual review", value: scanManual, tone: "neutral" },
        ...(reportSummary.total_waived ? [{ key: "ignored", label: "Ignored", value: reportSummary.total_waived, tone: "neutral" }] : []),
      ]
    : null
  const fixMetricCards = accounting && run.command === "fix"
    ? run.options?.propose && !run.applied
      ? [
          { key: "issues", label: "Issues scanned", value: accounting.findings_detected ?? 0, tone: "neutral" },
          { key: "ready", label: "Auto-fixes ready", value: accounting.patches_proposed ?? 0, tone: "success" },
          { key: "files", label: "Files to update", value: result?.diffs?.length ?? 0, tone: "neutral" },
        ]
      : [
          { key: "applied", label: "Fixes applied", value: accounting.patches_applied ?? 0, tone: "success" },
          { key: "files", label: "Files updated", value: accounting.files_modified_count ?? result?.diffs?.length ?? 0, tone: "neutral" },
          {
            key: "skipped",
            label: "Skipped / Rejected",
            value: (accounting.skipped_candidates ?? 0) + (accounting.patches_rejected ?? 0),
            tone: (accounting.patches_rejected ?? 0) > 0 ? "danger" : "neutral",
          },
        ]
    : null
  const summaryCards = scanMetricCards || fixMetricCards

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
      {run.state === "cancelled" ? (
        <ActionBanner
          kind="info"
          title="Operation cancelled"
          description="This operation was stopped before completion."
        />
      ) : run.state === "interrupted" ? (
        <ActionBanner
          kind="warning"
          title="Operation interrupted"
          description="The server stopped before this operation finished. Click the button above to run it again."
        />
      ) : isExecutionFailed ? (
        <ActionBanner
          kind="error"
          title="Operation Execution Failed"
          description={result?.error || `Command exited with non-zero status code ${run.exit_code}.`}
          actionLink={
            <Button size="sm" kind="tertiary" onClick={() => setErrorLogOpen(true)}>
              View error log
            </Button>
          }
        />
      ) : !embedded && isThresholdBlocked ? (
        <div className="run-status-strip is-error">
          <strong>Scan completed with blockers</strong>
          <span>Compatibility issues detected. Review issues below.</span>
        </div>
      ) : isExecutionClean && run.command === "validate" ? (
        <ActionBanner
          kind="success"
          title="Everything looks good — Validation passed"
          description={`Python syntax, manifests, and imports passed in ${seconds}s with 0 errors. Your upgraded modules are ready for runtime testing.`}
          actionLink={
            <Link to="/reports" className="om--btn om--btn--sm om--btn--primary" style={{ textDecoration: "none" }}>
              View reports →
            </Link>
          }
        />
      ) : isExecutionClean && run.command === "scan" && (result?.report?.summary?.total_active ?? 0) === 0 ? (
        <ActionBanner
          kind="success"
          title="Everything looks good — 0 active issues"
          description={`Scan finished in ${seconds}s with no active breaking changes${result?.report?.summary?.total_waived ? ` (${result.report.summary.total_waived} ignored)` : ""}. Download reports anytime.`}
          actionLink={
            <Link to="/reports" className="om--btn om--btn--sm om--btn--primary" style={{ textDecoration: "none" }}>
              Download reports →
            </Link>
          }
        />
      ) : isExecutionClean && run.command === "fix" && (run.options?.safe || run.applied) ? (
        isRolledBack ? (
          <ActionBanner
            kind="info"
            title="Changes rolled back"
            description="All files modified by this fix run were restored to their exact pre-fix contents."
          />
        ) : (
          <ActionBanner
            kind="success"
            title={`Applied ${accounting?.patches_applied ?? 0} fixes across ${accounting?.files_modified_count ?? result?.diffs?.length ?? 0} files`}
            description={`All reviewed changes were applied in ${seconds}s. Re-run Scan to confirm remaining manual issues or download reports.`}
            actionLink={
              <div style={{ display: "flex", gap: "0.5rem", alignItems: "center", flexWrap: "wrap" }}>
                {run.can_rollback && (
                  <Button
                    size="sm"
                    kind="tertiary"
                    renderIcon={Reset}
                    onClick={() => setRollbackOpen(true)}
                  >
                    Rollback changes
                  </Button>
                )}
                <Link to="/reports" className="om--btn om--btn--sm om--btn--primary" style={{ textDecoration: "none" }}>
                  Download reports →
                </Link>
              </div>
            }
          />
        )
      ) : isExecutionClean && run.command === "fix" && !run.options?.safe && !run.applied && failedItems.length > 0 ? (
        <ActionBanner
          kind="warning"
          title={`${failedItems.length} patch(es) failed validation and were excluded`}
          description="Valid fixes are ready to apply. Click View error log for details."
          actionLink={
            <Button size="sm" kind="tertiary" onClick={() => setErrorLogOpen(true)}>
              View error log
            </Button>
          }
        />
      ) : !embedded && isExecutionClean ? (
        <div className="run-status-strip is-success">
          <strong>{run.command.toUpperCase()} completed</strong>
          <span>
            {run.command === "fix" && run.applied
              ? "Reviewed mechanical codemods applied."
              : `Finished in ${seconds}s without errors.`}
          </span>
        </div>
      ) : null}

      {/* Main Execution Card */}
      {(() => {
        const inner = (
          <>
        {/* Run Metadata Strip (hidden in clean embedded views to reduce clutter) */}
        {!embedded && (
        <div
          style={{
            display: "flex",
            flexWrap: "wrap",
            gap: "1rem",
            alignItems: "center",
            paddingBottom: "0.75rem",
            borderBottom: "1px solid var(--om-border-subtle-01)",
          }}
        >
          <div style={{ display: "flex", gap: "0.5rem", alignItems: "center" }}>
            <span style={{ fontSize: "0.75rem", color: "var(--om-text-secondary)" }}>Run:</span>
            <Tag type="cool-gray" size="sm" style={{ margin: 0, fontFamily: "var(--app-font-mono)" }}>
              {runIdentifier(run, app?.project?.name, app?.runs)}
            </Tag>
          </div>

          <div style={{ display: "flex", gap: "0.5rem", alignItems: "center" }}>
            <span style={{ fontSize: "0.75rem", color: "var(--om-text-secondary)" }}>Started:</span>
            <span style={{ fontSize: "0.8125rem", color: "var(--om-text-primary)" }}>
              {new Date(run.created_at).toLocaleString()}
            </span>
          </div>

          <div style={{ display: "flex", gap: "0.5rem", alignItems: "center" }}>
            <span style={{ fontSize: "0.75rem", color: "var(--om-text-secondary)" }}>Outcome:</span>
            <Tag
              type={outcome.tone === "success" ? "green" : outcome.tone === "danger" ? "red" : outcome.tone === "warning" ? "warm-gray" : "cool-gray"}
              size="sm"
              style={{ margin: 0 }}
            >
              {run.exit_code !== undefined ? `Finished with exit code ${run.exit_code}` : outcome.label}
            </Tag>
          </div>

          <div style={{ display: "flex", gap: "0.5rem", alignItems: "center" }}>
            <span style={{ fontSize: "0.75rem", color: "var(--om-text-secondary)" }}>Duration:</span>
            <span style={{ fontSize: "0.8125rem", fontFamily: "var(--app-font-mono)", fontWeight: 600, color: "var(--om-text-primary)" }}>
              {seconds}s
            </span>
          </div>

          <div style={{ display: "flex", gap: "0.5rem", alignItems: "center", minWidth: 0, flex: 1 }}>
            <span style={{ fontSize: "0.75rem", color: "var(--om-text-secondary)", flexShrink: 0 }}>Folder:</span>
            <span
              style={{
                fontSize: "0.8125rem",
                fontFamily: "var(--app-font-mono)",
                color: "var(--om-text-secondary)",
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
        )}

        {/* High-level Operation Metrics */}
        {(accounting || summaryCards) && (
          <div>
            <SectionHeader
              title={run.command === "fix" ? "Fix summary" : run.command === "scan" ? "Scan summary" : "Summary"}
            />
            <div className="run-metrics-grid">
              {summaryCards
                ? summaryCards.map((c) => (
                    <div className={`run-metric-card run-metric-card--${c.tone}`} key={c.key}>
                      <span className="run-metric-label">{c.label}</span>
                      <strong>{String(c.value)}</strong>
                    </div>
                  ))
                : metrics.map(([key, value]) => {
                    const text = String(value)
                    const isPath = text.includes("/") || text.includes("\\")
                    const display = isPath ? text.split(/[\\/]/).pop() || text : text
                    const tone = key.includes("blocker") || key.includes("error") || key.includes("failed")
                      ? "danger"
                      : key.includes("applied") || key.includes("passed") || key.includes("safe")
                      ? "success"
                      : "neutral"
                    return (
                      <div className={`run-metric-card run-metric-card--${tone} ${isPath ? "run-metric-card--path" : ""}`} key={key} title={isPath ? text : undefined}>
                        <span className="run-metric-label">{key.replaceAll("_", " ")}</span>
                        <strong>{display}</strong>
                        {isPath && <code>{text}</code>}
                      </div>
                    )
                  })}
            </div>
          </div>
        )}

        {/* Result Checks Table (Doctor / Validate) */}
        {result?.checks && (
          <div>
            <SectionHeader title="Health Checks & Diagnostics" />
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

        {/* 3. INVESTIGATE LAYER: Execution Timeline, Raw Output (Accessible on Demand) */}
        {!embedded && (
        <div>
          <Accordion className="wb-investigate-accordion">
            <AccordionItem title={`Execution Details & Diagnostics (${run.events.length} timeline events)`}>
              <div style={{ display: "flex", flexDirection: "column", gap: "1rem", paddingTop: "0.5rem" }}>
                {/* Timeline Events */}
                {run.events.length > 0 && (
                  <div>
                    <div style={{ fontSize: "0.75rem", fontWeight: 600, color: "var(--om-text-secondary)", marginBottom: "0.35rem" }}>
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
                        backgroundColor: "var(--om-layer-02)",
                        border: "1px solid var(--om-border-subtle-01)",
                      }}
                    >
                      {run.events.map((event, i) => (
                        <div key={i} style={{ display: "flex", gap: "0.75rem", fontSize: "0.75rem", fontFamily: "var(--app-font-mono)", alignItems: "flex-start" }}>
                          <span style={{ color: "var(--om-text-secondary)", width: "5rem", flexShrink: 0 }}>
                            {new Date(event.at).toLocaleTimeString()}
                          </span>
                          <span style={{ color: "var(--om-text-primary)", wordBreak: "break-word" }}>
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
                    <div style={{ fontSize: "0.75rem", fontWeight: 600, color: "var(--om-text-secondary)", marginBottom: "0.25rem" }}>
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
                    <div style={{ fontSize: "0.75rem", fontWeight: 600, color: "var(--om-text-secondary)", marginBottom: "0.25rem" }}>
                      Rule Definition Specification
                    </div>
                    <CodeSnippet type="multi">{pretty(result.rule)}</CodeSnippet>
                  </div>
                )}
              </div>
            </AccordionItem>
          </Accordion>
        </div>
        )}
          </>
        )
        if (result?.report) return null
        if (embedded) {
          return (
            <div className="run-embedded-body">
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
              <div style={{ display: "flex", gap: "0.25rem" }}>
                <Button size="sm" kind="ghost" onClick={copyCommand} renderIcon={Copy}>
                  {copied ? "Copied!" : "Copy CLI command"}
                </Button>
                {result && (
                  <a
                    href={`/api/v1/runs/${run.id}/download`}
                    download
                    className="om--btn om--btn--sm om--btn--ghost"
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
          {scanMetricCards && (
            <div>
              <SectionHeader title="Scan summary" />
              <div className="run-metrics-grid">
                {scanMetricCards.map((c) => (
                  <div className={`run-metric-card run-metric-card--${c.tone}`} key={c.key}>
                    <span className="run-metric-label">{c.label}</span>
                    <strong>{String(c.value)}</strong>
                  </div>
                ))}
              </div>
            </div>
          )}
          <Findings report={result.report} rules={rules} heading="scan results" embedded={embedded} runId={run.id} />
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

      {/* Embedded Diffs */}
      {result?.diffs && result.diffs.length > 0 && (
        run.command === "fix" && (run.options?.safe || run.applied) ? (
          <Accordion className="wb-investigate-accordion">
            <AccordionItem title={`Applied changes (${result.diffs.length} files)`}>
              <DiffView items={result.diffs} />
            </AccordionItem>
          </Accordion>
        ) : (
          <DiffView items={result.diffs} />
        )
      )}

      <Modal
        open={rollbackOpen}
        onRequestClose={() => {
          setRollbackOpen(false)
          setForceRollback(false)
        }}
        modalHeading="Rollback applied fixes?"
        primaryButtonText={rollingBack ? "Rolling back…" : "Restore pre-fix files"}
        secondaryButtonText="Cancel"
        primaryButtonDisabled={rollingBack}
        danger
        onRequestSubmit={() => {
          void submitRollback()
        }}
        size="sm"
      >
        <div style={{ display: "flex", flexDirection: "column", gap: "0.75rem" }}>
          <span style={{ fontSize: "0.8125rem", color: "var(--om-text-secondary)" }}>
            This will atomically restore every file modified by this fix run to its exact pre-fix content.
          </span>
          <Checkbox
            id={`force-rollback-${run.id}`}
            labelText="Force rollback even if files were edited manually afterward"
            checked={forceRollback}
            onChange={(e) => setForceRollback(e.target.checked)}
          />
        </div>
      </Modal>

      <Modal
        open={errorLogOpen}
        onRequestClose={() => setErrorLogOpen(false)}
        modalHeading="Error Log"
        passiveModal
        size="lg"
      >
        {(() => {
          const rawLog = result?.error || result?.traceback || (result ? pretty(result) : `Exit code: ${run.exit_code}`)
          const errorSummaryText = failedItems.length > 0
            ? failedItems.map((item) => `[${item.status}] ${item.rule_id} | ${item.file_path}\n  Reason: ${item.reason}`).join("\n\n")
            : String(rawLog)
          const copyErrors = () => {
            void navigator.clipboard.writeText(errorSummaryText)
            setCopiedErrors(true)
            setTimeout(() => setCopiedErrors(false), 2000)
          }
          return (
            <div style={{ display: "flex", flexDirection: "column", gap: "0.75rem" }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "0.5rem", flexWrap: "wrap" }}>
                <span style={{ fontSize: "0.8125rem", color: "var(--om-text-secondary)" }}>
                  Exit code: <code>{String(run.exit_code ?? "unknown")}</code>
                  {failedItems.length > 0 ? ` · ${failedItems.length} failed item(s)` : ""}
                </span>
                <div style={{ display: "flex", gap: "0.5rem", alignItems: "center" }}>
                  <Button size="sm" kind="secondary" renderIcon={Copy} onClick={copyErrors}>
                    {copiedErrors ? "Copied" : "Copy errors"}
                  </Button>
                  {result && (
                    <a
                      href={`/api/v1/runs/${run.id}/download`}
                      download
                      className="om--btn om--btn--sm om--btn--ghost"
                      style={{ textDecoration: "none" }}
                    >
                      Download JSON
                    </a>
                  )}
                </div>
              </div>
              {failedItems.length > 0 ? (
                <DataTable
                  rows={failedItems}
                  columns={[
                    ["rule_id", "Rule"],
                    ["file_path", "File"],
                    ["status", "Status"],
                    ["reason", "Reason"],
                  ]}
                />
              ) : (
                <CodeSnippet type="multi">
                  {String(rawLog)}
                </CodeSnippet>
              )}
            </div>
          )
        })()}
      </Modal>
    </div>
  )
}
