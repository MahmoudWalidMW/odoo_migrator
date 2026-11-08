import { useState } from "react"
import { Accordion, AccordionItem, Button, CodeSnippet, Tag } from "@carbon/react"
import { Copy, Download } from "@carbon/icons-react"
import { type Run, type Data, pretty } from "./api"
import { ActionBanner, DataTable, Panel, SectionHeader, Status, StatTile } from "./ui"
import { Findings } from "./Findings"
import { DiffView } from "./DiffView"
import { runOutcome } from "./presentation"

function shellQuote(value: string) {
  return "'" + value.replaceAll("'", "'\\''") + "'"
}

export function RunView({ run, rules }: { run: Run; rules: Data[] }) {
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

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "1.25rem" }}>
      {/* 1. UNDERSTAND LAYER: High-Level Execution Outcome */}
      {isThresholdBlocked ? (
        <ActionBanner
          kind="error"
          title="Scan Completed with Confirmed Migration Blockers"
          description={
            <span>
              The migration engine completed analysis successfully (exit code 2), but identified breaking changes that block Odoo runtime execution. Inspect findings below.
            </span>
          }
        />
      ) : isExecutionFailed ? (
        <ActionBanner
          kind="error"
          title="Operation Execution Failed"
          description={result?.error || `Command exited with non-zero status code ${run.exit_code}. Review technical logs in the Investigate section below.`}
        />
      ) : isExecutionClean ? (
        <ActionBanner
          kind="success"
          title={`${run.command.toUpperCase()} execution completed cleanly`}
          description={
            run.command === "validate"
              ? "Static validation verified project syntax and manifest structure. (Note: Runtime migration compatibility requires resolving scan blockers)."
              : run.command === "fix" && run.applied
              ? "Safely applied reviewed mechanical codemods to project source files."
              : `The ${run.command} process finished without errors.`
          }
        />
      ) : null}

      {/* Main Execution Card */}
      <Panel
        title={`${run.command} execution overview`}
        subtitle={new Date(run.created_at).toLocaleString()}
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
        {/* Run Metadata Strip */}
        <div
          style={{
            display: "flex",
            padding: "0.625rem 0.875rem",
            backgroundColor: "var(--cds-layer-accent-01)",
            border: "1px solid var(--cds-border-subtle-01)",
            gap: "1.25rem",
            flexWrap: "wrap",
            alignItems: "center",
          }}
        >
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
              title="Operation Metrics"
              description="Summary of analysis counts, accounting, or patches generated by this execution."
            />
            <div className="stat-grid">
              {Object.entries(accounting)
                .filter(([, v]) => typeof v !== "object")
                .map(([key, v]) => (
                  <StatTile
                    key={key}
                    label={key.replaceAll("_", " ")}
                    value={String(v)}
                    status={
                      key.includes("blocker") || key.includes("error") || key.includes("failed")
                        ? "danger"
                        : key.includes("applied") || key.includes("passed") || key.includes("safe")
                        ? "success"
                        : "neutral"
                    }
                  />
                ))}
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

        {/* Results Table (Fixes) */}
        {result?.results && (
          <div>
            <SectionHeader
              title="Fix Candidates & Results"
              description="Status of codemod rule evaluations and patch eligibility."
            />
            <DataTable
              rows={result.results}
              columns={[
                ["file_path", "File"],
                ["rule_id", "Rule"],
                ["status", "Status"],
                ["reason", "Reason"],
              ]}
            />
          </div>
        )}

        {/* 3. INVESTIGATE LAYER: Full CLI command, Execution Timeline, Raw Output (Accessible on Demand) */}
        <div style={{ marginTop: "0.5rem" }}>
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
      </Panel>

      {/* Embedded Report Findings */}
      {result?.report && (
        <>
          <Findings report={result.report} rules={rules} />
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
