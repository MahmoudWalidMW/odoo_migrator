import { useEffect, useState } from "react"
import { Link } from "react-router-dom"
import {
  Button,
  Checkbox,
  Modal,
  Tag,
} from "./ds"
import { api, lines, type Data, type Run } from "./api"
import { useApp } from "./context"
import { ActionBanner, Empty, Panel, PathField, SelectField, TextField } from "./ui"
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

function OperationEmptyGuide({
  command,
  fromVersion,
  toVersion,
  isRunning,
}: {
  command: string
  fromVersion?: number
  toVersion?: number
  isRunning: boolean
}) {
  if (!["scan", "fix", "validate"].includes(command)) {
    return (
      <Empty compact title={`No ${command} operations yet`}>
        Trigger an execution above to view results and diagnostics.
      </Empty>
    )
  }

  const fromLabel = fromVersion ? `v${fromVersion}` : "Source"
  const toLabel = toVersion ? `v${toVersion}` : "Target"

  const copy: Record<
    string,
    { title: string; nodes: [string, string, string]; points: string[]; cta: string }
  > = {
    scan: {
      title: isRunning ? "Scanning your modules…" : "Ready for static analysis",
      nodes: [`Addons (${fromLabel})`, `Odoo ${toLabel} Rules`, "Issues Report"],
      points: [
        "Builds or reuses the target Odoo symbol index automatically",
        "Checks Python models, XML views, manifests, and deprecated APIs",
        "Read-only — zero files are modified on disk",
      ],
      cta: "Run scan",
    },
    fix: {
      title: isRunning ? "Generating diff preview…" : "Safe codemod preview",
      nodes: ["Scan Issues", "AST & XML Fixes", "Diff Preview"],
      points: [
        "Simulates allowlisted mechanical transforms in memory",
        "Generates line-by-line unified & split diffs for your review",
        "Nothing is written to disk until you explicitly apply",
      ],
      cta: "Generate preview",
    },
    validate: {
      title: isRunning ? "Validating modules…" : "Post-migration validation",
      nodes: ["Python AST", "Manifests & XML", "Ready Check"],
      points: [
        "Verifies Python syntax compilation across all modules",
        "Checks manifest structure, dependencies, and data file paths",
        "Confirms clean baseline before testing in Odoo runtime",
      ],
      cta: "Run validate",
    },
  }

  const cfg = copy[command]

  return (
    <div className="op-empty-guide">
      <svg
        className="op-empty-diagram"
        viewBox="0 0 560 92"
        fill="none"
        role="img"
        aria-label={`${cfg.nodes[0]} to ${cfg.nodes[1]} to ${cfg.nodes[2]}`}
      >
        <rect x="2" y="14" width="152" height="64" rx="8" fill="var(--om-layer-01)" stroke="var(--om-border-strong-01)" />
        <text x="78" y="42" textAnchor="middle" fill="var(--om-text-secondary)" fontSize="11" fontFamily="var(--app-font-mono)">01</text>
        <text x="78" y="60" textAnchor="middle" fill="var(--om-text-primary)" fontSize="12.5" fontWeight="600" fontFamily="var(--app-font-sans)">{cfg.nodes[0]}</text>

        <line x1="154" y1="46" x2="202" y2="46" stroke="var(--om-interactive-01)" strokeWidth="2" strokeDasharray={isRunning ? "4 4" : undefined} />
        <polygon points="198,41 206,46 198,51" fill="var(--om-interactive-01)" />

        <rect x="206" y="14" width="152" height="64" rx="8" fill="var(--om-layer-selected-01)" stroke="var(--om-interactive-01)" strokeWidth="1.5" />
        <text x="282" y="42" textAnchor="middle" fill="var(--om-interactive-01)" fontSize="11" fontFamily="var(--app-font-mono)">02</text>
        <text x="282" y="60" textAnchor="middle" fill="var(--om-text-primary)" fontSize="12.5" fontWeight="600" fontFamily="var(--app-font-sans)">{cfg.nodes[1]}</text>

        <line x1="358" y1="46" x2="406" y2="46" stroke="var(--om-interactive-01)" strokeWidth="2" strokeDasharray={isRunning ? "4 4" : undefined} />
        <polygon points="402,41 410,46 402,51" fill="var(--om-interactive-01)" />

        <rect x="410" y="14" width="148" height="64" rx="8" fill="var(--om-layer-01)" stroke="var(--om-border-strong-01)" />
        <text x="484" y="42" textAnchor="middle" fill="var(--om-text-secondary)" fontSize="11" fontFamily="var(--app-font-mono)">03</text>
        <text x="484" y="60" textAnchor="middle" fill="var(--om-text-primary)" fontSize="12.5" fontWeight="600" fontFamily="var(--app-font-sans)">{cfg.nodes[2]}</text>
      </svg>

      <div className="op-empty-copy">
        <h3>{cfg.title}</h3>
        <ul>
          {cfg.points.map((pt) => (
            <li key={pt}>{pt}</li>
          ))}
        </ul>
      </div>
    </div>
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
  const readSavedOptions = (pid: string, cmd: string): Data => {
    try {
      const raw = localStorage.getItem(`migrator-op-options:${pid}:${cmd}`)
      return raw ? JSON.parse(raw) : {}
    } catch {
      return {}
    }
  }

  const { project, runs, rules, start, cancel, error } = useApp()
  const [options, setOptions] = useState<Data>(() => readSavedOptions(project.id, command))
  const [selected, setSelected] = useState("")
  const [detail, setDetail] = useState<Run>()
  const [busy, setBusy] = useState(false)
  const [confirm, setConfirm] = useState(false)
  const [optionsOpen, setOptionsOpen] = useState(false)
  const [overridesOpen, setOverridesOpen] = useState(false)
  const [showPreviewFiles, setShowPreviewFiles] = useState(false)
  const [latestScanMeta, setLatestScanMeta] = useState<{ totalActive: number; safeAuto: number } | null>(null)
  const [ignoreCount, setIgnoreCount] = useState<number>(0)

  const latestCompletedScan = runs.find((r) => r.command === "scan" && r.state === "completed")

  const defaultBaselinePath = project.root
    ? `${project.root.replace(/\/+$/, "")}/.odoo-migrator/baseline.json`
    : ".odoo-migrator/baseline.json"

  useEffect(() => {
    if (command !== "scan") {
      setIgnoreCount(0)
      return
    }
    let live = true
    void api<{ entries?: unknown[] }>(
      `/projects/${project.id}/baseline?path=${encodeURIComponent(defaultBaselinePath)}`,
    )
      .then((res) => {
        if (!live) return
        const count = Array.isArray(res?.entries) ? res.entries.length : 0
        setIgnoreCount(count)
      })
      .catch(() => {
        if (live) setIgnoreCount(0)
      })
    return () => {
      live = false
    }
  }, [command, project.id, runs.length])

  useEffect(() => {
    if (command !== "fix" || !latestCompletedScan) {
      setLatestScanMeta(null)
      return
    }
    let live = true
    void api<Run>(`/runs/${latestCompletedScan.id}`)
      .then((r) => {
        if (!live) return
        const report = r.result?.report
        if (!report) return
        const active = (report.findings || []).filter((f: Data) => f.status !== "waived")
        const totalActive = report.summary?.total_active ?? active.length
        const safeAuto = active.filter((f: Data) => f.fix_policy === "safe_auto").length
        setLatestScanMeta({ totalActive, safeAuto })
      })
      .catch(() => {})
    return () => {
      live = false
    }
  }, [command, latestCompletedScan?.id, project.id])

  const relevant = runs.filter((r) => r.command === command)
  const id = selected || relevant[0]?.id
  const state = relevant.find((r) => r.id === id)?.state
  const activeCommandRun = relevant.find((run) => run.state === "queued" || run.state === "running")
  const isRunning = busy || Boolean(activeCommandRun)
  const set = (key: string, value: unknown) =>
    setOptions((v) => {
      const next = { ...v, [key]: value }
      try {
        const toSave = { ...next }
        delete toSave.files
        localStorage.setItem(`migrator-op-options:${project.id}:${command}`, JSON.stringify(toSave))
      } catch {}
      return next
    })

  useEffect(() => {
    setOptions(readSavedOptions(project.id, command))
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
      if (command === "scan") {
        opts.fail_on = opts.fail_on || "review"
      } else if (command === "fix") {
        if (mode === "safe") {
          if (!detail) return
          opts = {
            ...detail.options,
            safe: true,
            propose: false,
            allow_dirty: true,
            atomic_rollback: true,
            git_branch: options.git_branch ? String(options.git_branch).trim() || undefined : undefined,
            backup_dir: options.backup_dir || undefined,
          }
          previewId = detail.id
        } else {
          const { allow_dirty: _a, atomic_rollback: _r, git_branch: _g, backup_dir: _b, ...previewOpts } = opts
          opts = { ...previewOpts, propose: true, safe: false }
        }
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
  const scanReport = command === "scan" && detail?.state === "completed" ? detail.result?.report : undefined
  const scanActiveFindings = (scanReport?.findings || []).filter((f: Data) => f.status !== "waived")
  const scanSafeAuto = scanActiveFindings.filter((f: Data) => f.fix_policy === "safe_auto").length
  const hasCompletedScan = Boolean(scanReport)

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "0.75rem" }}>
      {/* Configuration & Trigger Card */}
      <Panel
        title={title || defaultTitles[command] || `${command} configuration`}
        compact
        className={`operation-card operation-card--${command}`}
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
          <div style={{ display: "flex", flexDirection: "column", gap: "0.75rem" }}>
            <div className="operation-inline-row" style={{ alignItems: "center" }}>
              {hasCompletedScan && (
                <Link
                  to={scanSafeAuto > 0 ? "/fixes" : "/reports"}
                  className="om--btn om--btn--md om--btn--primary"
                  style={{ textDecoration: "none" }}
                >
                  {scanSafeAuto > 0 ? `Preview ${scanSafeAuto} auto-fixes →` : "Download reports →"}
                </Link>
              )}
              <Button
                size="md"
                kind={hasCompletedScan ? "tertiary" : "primary"}
                disabled={isRunning}
                onClick={() => void launch()}
              >
                {isRunning ? <><span className="operation-spinner" aria-hidden="true" />Scanning…</> : hasCompletedScan ? "Re-run scan" : "Run scan"}
              </Button>
              {activeCommandRun && (
                <Button
                  size="sm"
                  kind="danger--ghost"
                  onClick={() => void cancel(activeCommandRun.id)}
                >
                  Cancel
                </Button>
              )}
              <Button
                size="sm"
                kind="ghost"
                onClick={() => setOptionsOpen((v) => !v)}
              >
                {optionsOpen ? "Hide options" : "Options"}
              </Button>
              {ignoreCount > 0 && (
                <Toggle
                  label={`Hide ${ignoreCount} ignored ${ignoreCount === 1 ? "issue" : "issues"}`}
                  value={Boolean(options.baseline)}
                  onChange={(v) => set("baseline", v ? defaultBaselinePath : "")}
                />
              )}
            </div>
            {optionsOpen && (
              <div
                style={{
                  padding: "0.75rem",
                  backgroundColor: "var(--om-layer-02)",
                  border: "1px solid var(--om-border-subtle-01)",
                  borderRadius: "6px",
                  maxWidth: "24rem",
                }}
              >
                <SelectField
                  label="Fail-on threshold"
                  value={options.fail_on || "review"}
                  onChange={(v) => set("fail_on", v)}
                  options={[
                    ["confirmed", "Confirmed blockers"],
                    ["high", "High confidence"],
                    ["review", "Any review issue"],
                  ]}
                />
              </div>
            )}
          </div>
        )}

        {command === "fix" && (
          <div style={{ display: "flex", flexDirection: "column", gap: "0.75rem" }}>
            {latestScanMeta && (latestScanMeta.totalActive === 0 || latestScanMeta.safeAuto === 0) && (
              <ActionBanner
                kind="success"
                title={latestScanMeta.totalActive === 0 ? "No active issues to fix" : "No automatic fixes available"}
                description={
                  latestScanMeta.totalActive === 0
                    ? "Your latest scan is clean. Download Summary & Technical reports anytime."
                    : `${latestScanMeta.totalActive} active issue(s) require manual review. Download Summary & Technical reports for your team.`
                }
                actionLink={
                  <Link to="/reports" className="om--btn om--btn--sm om--btn--primary" style={{ textDecoration: "none" }}>
                    View Reports →
                  </Link>
                }
              />
            )}
            {!detail && (!latestScanMeta || latestScanMeta.safeAuto > 0) && (
              <div className="fix-first-step">
                <strong>Step 2</strong>
                <span>Generate a preview to inspect line-by-line safe diffs before modifying any file.</span>
              </div>
            )}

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
                  backgroundColor: "var(--om-layer-accent-01)",
                  border: "1px solid var(--om-border-subtle-01)",
                  borderLeft: "3px solid var(--om-support-info)",
                  display: "flex",
                  flexDirection: "column",
                  gap: "0.35rem",
                }}
              >
                <div style={{ fontSize: "0.875rem", fontWeight: 600, color: "var(--om-text-primary)" }}>
                  No Eligible Automatic Patches Proposed
                </div>
                <div style={{ fontSize: "0.8125rem", color: "var(--om-text-secondary)", lineHeight: 1.4 }}>
                  The preview completed without error, but no automatic mechanical fixes matched (remaining issues require manual changes or already match target syntax). No files were modified.
                </div>
              </div>
            )}

            {showPreviewFiles && !detail?.options?.safe && !detail?.applied && detail?.result?.diffs?.length > 0 && (
                  <div
                    style={{
                      padding: "0.875rem",
                      backgroundColor: "var(--om-layer-accent-01)",
                      border: "1px solid var(--om-border-subtle-01)",
                      display: "flex",
                      flexDirection: "column",
                      gap: "0.5rem",
                    }}
                  >
                    <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "0.75rem" }}>
                      <span style={{ fontSize: "0.8125rem", fontWeight: 600, color: "var(--om-text-primary)" }}>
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
                      {detail?.result?.diffs?.map((d: Data) => {
                        const parts = String(d.file_path || "").replaceAll("\\", "/").split("/").filter(Boolean)
                        const shortLabel = parts.length <= 3 ? d.file_path : parts.slice(-3).join("/")
                        return (
                          <Toggle
                            key={d.file_path}
                            label={shortLabel}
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
                        )
                      })}
                    </div>
                    <span style={{ fontSize: "0.75rem", color: "var(--om-text-secondary)" }}>
                      Generate a new preview after changing the selection.
                    </span>
                  </div>
            )}

          </div>
        )}

        {command === "validate" && optionsOpen && (
          <div
            style={{
              padding: "0.75rem",
              backgroundColor: "var(--om-layer-02)",
              border: "1px solid var(--om-border-subtle-01)",
              borderRadius: "6px",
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
              "Ignore list output",
              "Default: .odoo-migrator/baseline.json",
            )}
            {text(
              "reason",
              "Note (optional)",
              "Saved in the ignore list so your team knows why it was skipped.",
            )}
            <Toggle
              label="Overwrite an existing ignore list"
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
              {activeCommandRun && (
                <Button
                  size="sm"
                  kind="danger--ghost"
                  onClick={() => void cancel(activeCommandRun.id)}
                >
                  Cancel
                </Button>
              )}
              {command === "fix" && (
                <>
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
                  {!detail?.options?.safe && !detail?.applied && detail?.result?.diffs?.length > 0 && (
                    <Button size="sm" kind="ghost" onClick={() => setShowPreviewFiles((open) => !open)}>
                      {showPreviewFiles ? "Hide files" : "Choose files"}
                    </Button>
                  )}
                </>
              )}
              {command === "validate" && (
                <Button size="sm" kind="ghost" onClick={() => setOptionsOpen((v) => !v)}>
                  {optionsOpen ? "Hide options" : "Options"}
                </Button>
              )}
              {advanced && command !== "validate" && (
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
              backgroundColor: "var(--om-layer-02)",
              border: "1px solid var(--om-border-subtle-01)",
            }}
          >
            <span style={{ fontSize: "0.75rem", color: "var(--om-text-secondary)" }}>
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
                <SelectField
                  label="From version override"
                  value={String(options.from_version || "")}
                  onChange={(v) => set("from_version", v ? Number(v) : undefined)}
                  options={[
                    ["", "Default (project setting)"],
                    ["14", "Odoo 14"],
                    ["15", "Odoo 15"],
                    ["16", "Odoo 16"],
                    ["17", "Odoo 17"],
                    ["18", "Odoo 18"],
                  ]}
                />
                <SelectField
                  label="To version override"
                  value={String(options.to_version || "")}
                  onChange={(v) => set("to_version", v ? Number(v) : undefined)}
                  options={[
                    ["", "Default (project setting)"],
                    ["17", "Odoo 17"],
                    ["18", "Odoo 18"],
                    ["19", "Odoo 19"],
                  ]}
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
        ) : (
          <div className="operation-unified-results">
            <OperationEmptyGuide
              command={command}
              fromVersion={project.migration?.from_version}
              toVersion={project.migration?.to_version}
              isRunning={isRunning}
            />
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

          <div className="fix-confirm-options" style={{ display: "flex", flexDirection: "column", gap: "0.5rem" }}>
            <TextField
              label="Create Git branch before applying (optional)"
              value={String(options.git_branch ?? "")}
              onChange={(v) => set("git_branch", v)}
              help="Example: upgrade/odoo-19 (leave empty to apply on current branch)"
            />
            {options.backup_dir && (
              <span style={{ color: "var(--om-text-secondary)", fontSize: "0.75rem" }}>
                Backup directory: <code style={{ color: "var(--om-text-primary)" }}>{options.backup_dir}</code>
              </span>
            )}
          </div>
        </div>
      </Modal>
    </div>
  )
}
