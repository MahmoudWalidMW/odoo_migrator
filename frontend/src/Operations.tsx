import { useEffect, useState } from "react"
import {
  Button,
  Checkbox,
  Modal,
  Tag,
} from "@carbon/react"
import { api, lines, type Data, type Run } from "./api"
import { useApp } from "./context"
import { Empty, Panel, PathField, SelectField, TextField } from "./ui"
import { RunView } from "./RunView"
import { formatRunLabel } from "./presentation"

export function Toggle({
  label,
  value,
  onChange,
}: {
  label: string
  value: boolean
  onChange: (v: boolean) => void
}) {
  const id = "toggle-" + label.toLowerCase().replace(/[^a-z0-9]+/g, "-")
  return (
    <Checkbox
      id={id}
      labelText={label}
      checked={value}
      onChange={(e) => onChange(e.target.checked)}
    />
  )
}

export function Operation({
  command,
  workflowStep,
  title,
}: {
  command: string
  workflowStep?: number
  title?: string
}) {
  const { project, runs, rules, start, error } = useApp()
  const [options, setOptions] = useState<Data>({})
  const [selected, setSelected] = useState("")
  const [detail, setDetail] = useState<Run>()
  const [busy, setBusy] = useState(false)
  const [confirm, setConfirm] = useState(false)
  const [applyOptionsOpen, setApplyOptionsOpen] = useState(false)
  const [overridesOpen, setOverridesOpen] = useState(false)
  const [showPreviewFiles, setShowPreviewFiles] = useState(false)

  const relevant = runs.filter((r) => r.command === command)
  const id = selected || relevant[0]?.id
  const state = relevant.find((r) => r.id === id)?.state
  const isRunning = busy || relevant.some((run) => run.state === "queued" || run.state === "running")
  const set = (key: string, value: unknown) => setOptions((v) => ({ ...v, [key]: value }))

  useEffect(() => {
    setOptions({})
    setSelected("")
    setDetail(undefined)
    setShowPreviewFiles(false)
  }, [project.id, command])

  useEffect(() => {
    if (!id) {
      setDetail(undefined)
      return
    }
    let live = true
    const load = () =>
      api<Run>("/runs/" + id)
        .then((r) => {
          if (live) setDetail(r)
        })
        .catch(error)
    void load()
    const timer = setInterval(() => {
      if (state === "queued" || state === "running") void load()
    }, 1000)
    return () => {
      live = false
      clearInterval(timer)
    }
  }, [id, state, project.id])

  async function launch(mode?: string) {
    setBusy(true)
    try {
      let opts = { ...options }
      let previewId: string | undefined
      if (command === "fix") {
        if (mode === "safe") {
          if (!detail) return
          opts = {
            ...detail.options,
            safe: true,
            propose: false,
            allow_dirty: Boolean(options.allow_dirty),
            backup_dir: options.backup_dir || undefined,
          }
          previewId = detail.id
        } else opts = { ...opts, propose: true, safe: false }
      }
      const run = await start(command, opts, previewId, workflowStep)
      if (run) setSelected(run.id)
      setConfirm(false)
    } finally {
      setBusy(false)
    }
  }

  const text = (key: string, label: string, help?: string, multiline = false) => (
    <TextField
      label={label}
      value={Array.isArray(options[key]) ? options[key].join("\n") : String(options[key] ?? "")}
      onChange={(v) => set(key, multiline ? lines(v) : v)}
      help={help}
      multiline={multiline}
    />
  )

  const path = (key: string, label: string, help?: string) => (
    <PathField
      pid={project.id}
      label={label}
      value={options[key] || ""}
      onChange={(v) => set(key, v)}
      help={help}
    />
  )

  const cacheFolder = (cachePath: string) => {
    if (!cachePath) return ""
    const normalized = String(cachePath).replaceAll("\\", "/")
    return normalized.toLowerCase().endsWith(".json") ? normalized.slice(0, normalized.lastIndexOf("/")) || "/" : normalized
  }

  const setCacheFolder = (folder: string) => {
    const clean = folder.replace(/[\\/]+$/, "")
    set("cache_path", clean ? `${clean}/target-v${project.migration?.to_version || 19}-index.json` : undefined)
  }

  const defaultIndexCacheFolder = `${project.root.replace(/[\\/]+$/, "")}/.odoo-migrator/cache`

  const defaultTitles: Record<string, string> = {
    scan: "Scan your addons",
    fix: "Review and apply safe fixes",
    validate: "Validate project",
    doctor: "Environment health",
    index: "Target source index",
    baseline: "Create a baseline",
    report: "Open a saved report",
    explain: "Explain a migration rule",
  }

  const advanced = !["explain", "report", "scan", "fix"].includes(command)
  const previewFiles = (detail?.result?.diffs ?? []).map((d: Data) => d.file_path)
  const selectedFiles = Array.isArray(options.files) ? options.files : []
  const allPreviewFilesSelected =
    previewFiles.length > 0 && previewFiles.every((filePath: string) => selectedFiles.includes(filePath))
  const canApplyFixes = Boolean(
    command === "fix" &&
      detail?.options?.propose &&
      detail.state === "completed" &&
      !detail.applied &&
      detail.result?.diffs?.length,
  )

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "0.75rem" }}>
      {/* Configuration & Trigger Card */}
      <Panel
        title={title || defaultTitles[command] || `${command} configuration`}
        compact
        className={`operation-card operation-card--${command}`}
        badge={
          <Tag type="cool-gray" size="sm" style={{ margin: 0 }}>
            {command}
          </Tag>
        }
        actions={
          relevant.length > 0 ? (
            <div className="operation-results-picker">
              <SelectField
                label="Results"
                size="sm"
                value={id || ""}
                onChange={setSelected}
                options={relevant.map((r) => [
                  r.id,
                  formatRunLabel(r, project.name, r.state, runs),
                ])}
              />
            </div>
          ) : undefined
        }
      >
        {command === "scan" && (
          <div className="operation-inline-row">
            <div className="scan-options-grid">
              <SelectField
                label="Fail-on threshold"
                value={options.fail_on || "confirmed"}
                onChange={(v) => set("fail_on", v)}
                options={[
                  ["confirmed", "Confirmed blockers"],
                  ["high", "High confidence"],
                  ["review", "Any review finding"],
                ]}
              />
            </div>
            <Button
              size="md"
              kind="primary"
              disabled={isRunning}
              onClick={() => void launch()}
            >
              {isRunning ? <><span className="operation-spinner" aria-hidden="true" />Running</> : "Run scan"}
            </Button>
            {advanced && (
              <Button
                size="sm"
                kind="ghost"
                onClick={() => setOverridesOpen((v) => !v)}
              >
                {overridesOpen ? "Hide overrides" : "Temporary configuration overrides"}
              </Button>
            )}
          </div>
        )}

        {command === "fix" && (
          <div style={{ display: "flex", flexDirection: "column", gap: "0.75rem" }}>
            {!detail && (
              <div className="fix-first-step">
                <strong>Start here</strong>
                <span>Generate a preview to see the safe fixes available for this project.</span>
              </div>
            )}
            <div
              className="operation-workflow-note"
              style={{
                display: "none",
                padding: "0.75rem 1rem",
                backgroundColor: "var(--cds-layer-accent-01)",
                borderLeft: "3px solid var(--cds-interactive-01)",
                fontSize: "0.8125rem",
                color: "var(--cds-text-primary)",
                lineHeight: 1.4,
              }}
            >
              <strong>Workflow:</strong> Select Scope → Generate Preview → Review Diffs → Apply Reviewed Preview → Validate. Only allowlisted mechanical fixes can be applied automatically. Python field states, logic overrides, and manual-policy rules require manual developer review.
            </div>

            {detail && path("target_path", "Target module or directory (optional)")}

            <div
              className="fix-scope-fields"
              style={{
                display: "none",
                gridTemplateColumns: "repeat(auto-fit, minmax(280px, 1fr))",
                gap: "0.75rem",
              }}
            >
              {text(
                "files",
                "Selected file paths",
                "One path per line. Empty means all files in the target.",
                true,
              )}
              {text(
                "rules",
                "Selected rule IDs",
                "One rule per line. Empty means all active rules.",
                true,
              )}
            </div>

            {/* Zero-diffs / No-op informative callout */}
            {detail && detail.options?.propose && detail.state === "completed" && (!detail.result?.diffs || detail.result?.diffs?.length === 0) && (
              <div
                style={{
                  padding: "1rem",
                  backgroundColor: "var(--cds-layer-accent-01)",
                  border: "1px solid var(--cds-border-subtle-01)",
                  borderLeft: "3px solid var(--cds-support-info)",
                  display: "flex",
                  flexDirection: "column",
                  gap: "0.35rem",
                }}
              >
                <div style={{ fontSize: "0.875rem", fontWeight: 600, color: "var(--cds-text-primary)" }}>
                  No Eligible Automatic Patches Proposed
                </div>
                <div style={{ fontSize: "0.8125rem", color: "var(--cds-text-secondary)", lineHeight: 1.4 }}>
                  The preview run completed without error, but no candidates were eligible for automatic mechanical fixes (either findings require manual developer intervention or code already matches target syntax). No files were modified. You may safely proceed to the next stage.
                </div>
              </div>
            )}

            {detail?.result?.diffs?.length > 0 && (
              <div className="fix-preview-file-picker">
                <Button size="sm" kind="ghost" onClick={() => setShowPreviewFiles((open) => !open)}>
                  {showPreviewFiles ? "Hide file selection" : "Choose files for preview"}
                </Button>
                {showPreviewFiles && (
                  <div
                    style={{
                      padding: "0.875rem",
                      backgroundColor: "var(--cds-layer-accent-01)",
                      border: "1px solid var(--cds-border-subtle-01)",
                      display: "flex",
                      flexDirection: "column",
                      gap: "0.5rem",
                    }}
                  >
                    <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "0.75rem" }}>
                      <span style={{ fontSize: "0.8125rem", fontWeight: 600, color: "var(--cds-text-primary)" }}>
                        Select files ({detail?.result?.diffs?.length || 0})
                      </span>
                      <Button
                        size="sm"
                        kind="ghost"
                        onClick={() => set("files", allPreviewFilesSelected ? [] : previewFiles)}
                      >
                        {allPreviewFilesSelected ? "Clear all" : "Select all"}
                      </Button>
                    </div>
                    <div className="fix-preview-file-list" style={{ display: "flex", flexDirection: "column", gap: "0.35rem" }}>
                      {detail?.result?.diffs?.map((d: Data) => (
                        <Toggle
                          key={d.file_path}
                          label={d.file_path}
                          value={(options.files || []).includes(d.file_path)}
                          onChange={(on) =>
                            set(
                              "files",
                              on
                                ? [...(options.files || []), d.file_path]
                                : (options.files || []).filter((p: string) => p !== d.file_path),
                            )
                          }
                        />
                      ))}
                    </div>
                    <span style={{ fontSize: "0.75rem", color: "var(--cds-text-secondary)" }}>
                      Generate a new preview after changing the selection.
                    </span>
                  </div>
                )}
              </div>
            )}

            {detail && <div>
              <Button
                size="sm"
                kind="ghost"
                onClick={() => setApplyOptionsOpen((v) => !v)}
              >
                Apply options
              </Button>
              {applyOptionsOpen && (
                <div
                  style={{
                    display: "flex",
                    flexDirection: "column",
                    gap: "0.75rem",
                    padding: "0.875rem",
                    backgroundColor: "var(--cds-layer-02)",
                    border: "1px solid var(--cds-border-subtle-01)",
                    marginTop: "0.5rem",
                  }}
                >
                  {path("backup_dir", "Backup directory (optional)")}
                  <Toggle
                    label="Allow modifying dirty Git working tree"
                    value={Boolean(options.allow_dirty)}
                    onChange={(v) => set("allow_dirty", v)}
                  />
                  <span style={{ fontSize: "0.75rem", color: "var(--cds-text-secondary)", lineHeight: 1.4 }}>
                    Protected by default: safe fixes are blocked when Git has uncommitted changes. Turn this on only to allow fixes on a dirty tree.
                  </span>
                </div>
              )}
            </div>}
          </div>
        )}

        {command === "validate" && (
          <div
            style={{
              padding: "0.75rem",
              backgroundColor: "var(--cds-layer-02)",
              border: "1px solid var(--cds-border-subtle-01)",
            }}
          >
            <Toggle
              label="Check idempotence (no safe fixes remain)"
              value={Boolean(options.idempotence)}
              onChange={(v) => set("idempotence", v)}
            />
          </div>
        )}

        {command === "index" && (
          <div style={{ display: "flex", flexDirection: "column", gap: "0.75rem" }}>
            <PathField
              pid={project.id}
              label="Index cache folder (optional)"
              value={cacheFolder(options.cache_path || defaultIndexCacheFolder)}
              onChange={setCacheFolder}
              help="Choose a folder only. The cache file name is generated automatically. Leave empty to use the project cache folder."
            />
            <Toggle
              label="Force a complete index rebuild"
              value={Boolean(options.force)}
              onChange={(v) => set("force", v)}
            />
          </div>
        )}

        {command === "baseline" && (
          <div style={{ display: "flex", flexDirection: "column", gap: "0.75rem" }}>
            {path(
              "output",
              "Baseline output",
              "Default: .odoo-migrator/baseline.json",
            )}
            {text(
              "reason",
              "Waiver reason",
              "Required for blocker and high-confidence findings.",
            )}
            <Toggle
              label="Overwrite an existing baseline"
              value={Boolean(options.force)}
              onChange={(v) => set("force", v)}
            />
          </div>
        )}

        {command === "report" && path("input_file", "Report JSON path")}

        {command === "explain" && (
          <SelectField
            label="Rule"
            value={options.rule_id || ""}
            onChange={(v) => set("rule_id", v)}
            options={[
              ["", "Select a rule"],
              ...rules.map(
                (r) => [r.rule_id, r.rule_id + " · " + r.title] as [string, string],
              ),
            ]}
          />
        )}

        {/* Action Row (non-scan commands; scan button is inline above) */}
        {command !== "scan" && (
          <div className="operation-action-row" style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: "0.625rem" }}>
            <div style={{ display: "flex", gap: "0.625rem", flexWrap: "wrap", alignItems: "center" }}>
              <Button
                size="md"
                kind={command === "fix" && canApplyFixes ? "tertiary" : "primary"}
                disabled={isRunning}
                onClick={() => void launch()}
              >
                {isRunning ? <><span className="operation-spinner" aria-hidden="true" />Running</> : command === "fix" ? "Generate preview" : "Run " + command}
              </Button>
              {command === "fix" && (
                <Button
                  size="md"
                  kind={canApplyFixes ? "primary" : "tertiary"}
                  disabled={
                    isRunning ||
                    !detail?.options?.propose ||
                    detail.state !== "completed" ||
                    detail.applied ||
                    !detail.result?.diffs?.length
                  }
                  onClick={() => setConfirm(true)}
                >
                  Apply safe fixes
                </Button>
              )}
              {advanced && (
                <Button
                  size="sm"
                  kind="ghost"
                  onClick={() => setOverridesOpen((v) => !v)}
                >
                  {overridesOpen ? "Hide overrides" : "Temporary configuration overrides"}
                </Button>
              )}
            </div>
          </div>
        )}

        {advanced && overridesOpen && (
          <div
            style={{
              display: "flex",
              flexDirection: "column",
              gap: "0.75rem",
              padding: "0.875rem",
              backgroundColor: "var(--cds-layer-02)",
              border: "1px solid var(--cds-border-subtle-01)",
            }}
          >
            <span style={{ fontSize: "0.75rem", color: "var(--cds-text-secondary)" }}>
              These override values affect this operation only and will not be saved to TOML.
            </span>
            {path("config", "Configuration file (optional)")}
            {command !== "index" &&
              text("addons_paths", "Addons paths", "One path per line.", true)}
            {command === "scan" && (
              <div className="operation-advanced-grid">
                {path("baseline", "Baseline comparison (optional)", "Compare this scan with a saved baseline.")}
                {path("output_file", "JSON report copy (optional)")}
              </div>
            )}
            <div
              style={{
                display: "grid",
                gridTemplateColumns: "repeat(auto-fit, minmax(280px, 1fr))",
                gap: "0.75rem",
              }}
            >
              {path("community_path", "Community source (optional)")}
              {path("enterprise_path", "Enterprise source (optional)")}
            </div>
            {!["doctor", "index"].includes(command) && (
              <div
                style={{
                  display: "grid",
                  gridTemplateColumns: "1fr 1fr",
                  gap: "0.75rem",
                }}
              >
                <TextField
                  label="From version override"
                  type="number"
                  value={String(options.from_version || "")}
                  onChange={(v) => set("from_version", v ? Number(v) : undefined)}
                />
                <TextField
                  label="To version override"
                  type="number"
                  value={String(options.to_version || "")}
                  onChange={(v) => set("to_version", v ? Number(v) : undefined)}
                />
              </div>
            )}
          </div>
        )}

        {/* Unified Output / Result Viewer */}
        {detail ? (
          <div className="operation-unified-results">
            <RunView run={detail} rules={rules} embedded />
          </div>
        ) : ["scan", "fix"].includes(command) ? null : (
          <div className="operation-unified-results">
            <Empty compact title={`No ${command} operations yet`}>
              Trigger an execution above to view results and diagnostics.
            </Empty>
          </div>
        )}
      </Panel>

      {/* Fix Confirmation Modal */}
      <Modal
        open={confirm}
        onRequestClose={() => setConfirm(false)}
        modalHeading="Confirm safe fixes"
        primaryButtonText="Apply safe fixes"
        secondaryButtonText="Cancel"
        primaryButtonDisabled={isRunning}
        onRequestSubmit={() => {
          void launch("safe")
        }}
        size="md"
      >
        <div style={{ display: "flex", flexDirection: "column", gap: "0.875rem" }}>
          <div className="fix-confirm-note">
            This will update the project files using the safe fixes from your preview.
            Review the summary below before continuing.
          </div>

          <div className="fix-confirm-summary">
            <div><strong>{detail?.result?.diffs?.length || 0}</strong><span>files to update</span></div>
            <div><strong>{detail?.result?.accounting?.patches_proposed || 0}</strong><span>safe fixes</span></div>
          </div>

          <details className="fix-confirm-details">
            <summary>Review files before applying</summary>
            <div className="fix-confirm-file-list">
              {detail?.result?.diffs?.map((d: Data) => (
                <span key={d.file_path}>{d.file_path}</span>
              ))}
            </div>
          </details>

          <div className="fix-confirm-options">
            <span style={{ color: "var(--cds-text-secondary)" }}>
              Backup:{" "}
              <span style={{ color: "var(--cds-text-primary)" }}>
                {options.backup_dir || "No backup directory selected"}
              </span>
            </span>
            <span style={{ color: "var(--cds-text-secondary)" }}>
              Protect uncommitted changes:{" "}
              <strong style={{ color: !options.allow_dirty ? "var(--cds-support-success)" : "var(--cds-support-warning)" }}>
                {!options.allow_dirty ? "Yes" : "No"}
              </strong>
            </span>
          </div>
        </div>
      </Modal>
    </div>
  )
}
