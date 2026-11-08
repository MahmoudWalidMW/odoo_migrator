import { useState } from "react"
import { Button, Tag } from "@carbon/react"
import { type Run, type Data, pretty } from "./api"
import { DataTable, Panel, Status, StatTile } from "./ui"
import { Findings } from "./Findings"
import { DiffView } from "./DiffView"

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

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "1rem" }}>
      <Panel
        title={`${run.command} execution`}
        subtitle={new Date(run.created_at).toLocaleString()}
        badge={<Status value={run.state} />}
        actions={
          <div style={{ display: "flex", gap: "0.5rem" }}>
            <Button
              size="sm"
              kind="tertiary"
              onClick={copyCommand}
            >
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
            padding: "0.75rem",
            backgroundColor: "var(--cds-layer-accent-01)",
            border: "1px solid var(--cds-border-subtle-01)",
            gap: "1rem",
            flexWrap: "wrap",
            alignItems: "center",
          }}
        >
          <div style={{ display: "flex", gap: "0.35rem", alignItems: "center" }}>
            <span style={{ fontSize: "0.75rem", color: "var(--cds-text-secondary)" }}>
              Exit code:
            </span>
            <Tag
              type={run.exit_code === 0 ? "green" : run.exit_code !== undefined ? "red" : "cool-gray"}
              size="sm"
              style={{ margin: 0 }}
            >
              {run.exit_code !== undefined ? `exit ${run.exit_code}` : "running"}
            </Tag>
          </div>

          <div style={{ display: "flex", gap: "0.35rem", alignItems: "center" }}>
            <span style={{ fontSize: "0.75rem", color: "var(--cds-text-secondary)" }}>
              Duration:
            </span>
            <span style={{ fontSize: "0.8125rem", fontFamily: "var(--app-font-mono)", fontWeight: 500, color: "var(--cds-text-primary)" }}>
              {seconds}s
            </span>
          </div>

          <div style={{ display: "flex", gap: "0.35rem", alignItems: "center", minWidth: 0, flex: 1 }}>
            <span style={{ fontSize: "0.75rem", color: "var(--cds-text-secondary)" }}>
              Directory:
            </span>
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

        {/* Command Box */}
        <div>
          <div style={{ fontSize: "0.75rem", fontWeight: 600, color: "var(--cds-text-secondary)", marginBottom: "0.25rem" }}>
            Command invocation
          </div>
          <div
            style={{
              padding: "0.75rem",
              backgroundColor: "var(--cds-layer-accent-01)",
              border: "1px solid var(--cds-border-subtle-01)",
              fontFamily: "var(--app-font-mono)",
              fontSize: "0.8125rem",
              color: "var(--cds-text-primary)",
              whiteSpace: "pre-wrap",
              wordBreak: "break-all",
              overflowX: "auto",
            }}
          >
            <span style={{ color: "var(--cds-interactive-01)", userSelect: "none", marginRight: "0.5rem" }}>
              $
            </span>
            {run.command_text}
          </div>
        </div>

        {/* Execution Events */}
        {run.events.length > 0 && (
          <div>
            <div style={{ fontSize: "0.75rem", fontWeight: 600, color: "var(--cds-text-secondary)", marginBottom: "0.35rem" }}>
              Execution timeline ({run.events.length} events)
            </div>
            <div
              style={{
                display: "flex",
                flexDirection: "column",
                gap: "0.25rem",
                maxHeight: "12rem",
                overflowY: "auto",
                padding: "0.625rem",
                backgroundColor: "var(--cds-layer-accent-01)",
                border: "1px solid var(--cds-border-subtle-01)",
              }}
            >
              {run.events.map((event, i) => (
                <div key={i} style={{ display: "flex", gap: "0.5rem", fontSize: "0.75rem", fontFamily: "var(--app-font-mono)", alignItems: "flex-start" }}>
                  <span style={{ color: "var(--cds-text-secondary)", width: "4.5rem", flexShrink: 0 }}>
                    {new Date(event.at).toLocaleTimeString()}
                  </span>
                  <span style={{ color: "var(--cds-text-primary)", wordBreak: "break-word" }}>
                    {event.message}
                  </span>
                </div>
              ))}
            </div>
          </div>
        )}

        {/* Error Callout */}
        {result?.error && (
          <div
            style={{
              padding: "0.75rem",
              backgroundColor: "var(--cds-layer-accent-01)",
              borderLeft: "3px solid var(--cds-support-error)",
            }}
          >
            <div style={{ fontSize: "0.8125rem", fontWeight: 600, color: "var(--cds-support-error)", marginBottom: "0.25rem" }}>
              Operation error
            </div>
            <div style={{ fontSize: "0.8125rem", color: "var(--cds-text-primary)", fontFamily: "var(--app-font-mono)", whiteSpace: "pre-wrap" }}>
              {result.error}
            </div>
          </div>
        )}

        {/* Summary Metric Tiles */}
        {accounting && (
          <div>
            <div style={{ fontSize: "0.75rem", fontWeight: 600, color: "var(--cds-text-secondary)", marginBottom: "0.5rem" }}>
              Operation metrics
            </div>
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
            <div style={{ fontSize: "0.75rem", fontWeight: 600, color: "var(--cds-text-secondary)", marginBottom: "0.5rem" }}>
              Diagnostics & health checks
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

        {/* Issues Table */}
        {result?.issues && (
          <div>
            <div style={{ fontSize: "0.75rem", fontWeight: 600, color: "var(--cds-text-secondary)", marginBottom: "0.5rem" }}>
              Detected issues
            </div>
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
            <div style={{ fontSize: "0.75rem", fontWeight: 600, color: "var(--cds-text-secondary)", marginBottom: "0.5rem" }}>
              Fix results
            </div>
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

        {/* Diagnostics Table */}
        {result?.diagnostics?.length > 0 && (
          <div>
            <div style={{ fontSize: "0.75rem", fontWeight: 600, color: "var(--cds-text-secondary)", marginBottom: "0.5rem" }}>
              Diagnostics
            </div>
            <DataTable
              rows={result?.diagnostics || []}
              columns={[
                ["code", "Code"],
                ["message", "Message"],
              ]}
            />
          </div>
        )}

        {/* Baseline Table */}
        {result?.baseline && (
          <div>
            <div style={{ fontSize: "0.75rem", fontWeight: 600, color: "var(--cds-text-secondary)", marginBottom: "0.5rem" }}>
              Baseline entries
            </div>
            <DataTable
              rows={result.baseline.entries}
              columns={[
                ["rule_id", "Rule"],
                ["file_path", "File"],
                ["reason", "Waiver reason"],
              ]}
            />
          </div>
        )}

        {/* Rule Inspection */}
        {result?.rule && (
          <div>
            <div style={{ fontSize: "0.75rem", fontWeight: 600, color: "var(--cds-text-secondary)", marginBottom: "0.25rem" }}>
              Rule definition
            </div>
            <pre
              style={{
                margin: 0,
                padding: "0.75rem",
                backgroundColor: "var(--cds-layer-accent-01)",
                border: "1px solid var(--cds-border-subtle-01)",
                fontFamily: "var(--app-font-mono)",
                fontSize: "0.8125rem",
                whiteSpace: "pre-wrap",
              }}
            >
              {pretty(result.rule)}
            </pre>
          </div>
        )}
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

      {/* Embedded Diffs */}
      {result?.diffs && result.diffs.length > 0 && <DiffView items={result.diffs} />}
    </div>
  )
}
