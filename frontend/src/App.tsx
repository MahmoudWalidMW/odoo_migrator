import { useCallback, useEffect, useState, type ReactNode } from "react"
import { useTheme } from "next-themes"
import { Link, NavLink, Route, Routes, useLocation } from "react-router-dom"
import {
  Button,
  Modal,
  Tab,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableHeader,
  TableRow,
  TabList,
  TabPanel,
  TabPanels,
  Tabs,
  Tag,
  Theme,
} from "@carbon/react"
import { api, session, type Data, type Project, type Run } from "./api"
import { Context, useApp } from "./context"
import { ActionBanner, DataTable, Empty, PageHeader, Panel, PathField, SectionHeader, Status, StatTile, TextField } from "./ui"
import { Operation } from "./Operations"
import { Settings } from "./Settings"
import { Reports } from "./Reports"
import { Workflow } from "./Workflow"
import { RunView } from "./RunView"
import { migrationLabel, runOutcome, toneTag } from "./presentation"
import { Analytics, CheckmarkOutline, Code, Document, Flow, SettingsAdjust, Terminal } from "@carbon/icons-react"

type NavEntry = [string, string, ReactNode]
type NavGroup = { group: string; items: NavEntry[] }

const navItems: NavGroup[] = [
  { group: "Workflow", items: [["/", "Overview", <Analytics size={16} />], ["/workflow", "Migration workflow", <Flow size={16} />]] },
  { group: "Analysis & remediation", items: [["/scan", "Findings", <Code size={16} />], ["/fixes", "Fixes & diffs", <CheckmarkOutline size={16} />], ["/validation", "Validation", <CheckmarkOutline size={16} />]] },
  { group: "History & audit", items: [["/reports", "Reports", <Document size={16} />], ["/baselines", "Baselines", <Document size={16} />], ["/runs", "Runs", <Terminal size={16} />]] },
  { group: "Configuration", items: [["/environment", "Environment", <SettingsAdjust size={16} />], ["/settings", "Project settings", <SettingsAdjust size={16} />]] },
]

const allNav: NavEntry[] = navItems.flatMap((g) => g.items)

function ThemeToggle() {
  const { theme, setTheme, resolvedTheme } = useTheme()

  return (
    <div style={{ position: "relative", display: "inline-flex", alignItems: "center" }}>
      <Button
        size="sm"
        kind="ghost"
        aria-label="Toggle theme"
        title={resolvedTheme === "dark" ? "Switch to light theme" : "Switch to dark theme"}
        onClick={() => setTheme(resolvedTheme === "dark" ? "light" : "dark")}
      >
        <span style={{ marginRight: "0.35rem" }}>
          {resolvedTheme === "dark" ? "☀️" : "🌙"}
        </span>
        <span>{resolvedTheme === "dark" ? "Light" : "Dark"}</span>
      </Button>

      {/* Hidden select for test automation compatibility */}
      <select
        aria-label="Color mode"
        value={theme || "system"}
        onChange={(e) => setTheme(e.target.value)}
        className="visually-hidden"
      >
        <option value="system">system</option>
        <option value="light">light</option>
        <option value="dark">dark</option>
      </select>
    </div>
  )
}

function Navigation({ close }: { close?: () => void }) {
  const location = useLocation()

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "0.875rem" }}>
      {navItems.map((group) => (
        <div key={group.group}>
          <div
            style={{
              fontSize: "0.75rem",
              fontWeight: 600,
              color: "var(--cds-text-secondary)",
              padding: "0 0.5rem",
              marginBottom: "0.25rem",
            }}
          >
            {group.group}
          </div>
          <div style={{ display: "flex", flexDirection: "column", gap: "0.15rem" }}>
            {group.items.map(([path, title, icon]) => {
              const active = location.pathname === path
              return (
                <NavLink
                  key={path}
                  to={path}
                  onClick={close}
                  className={`nav-link-btn ${active ? "is-active" : ""}`}
                >
                  <span className="nav-link-content">{icon}{title}</span>
                  {active && (
                    <span
                      style={{
                        width: "6px",
                        height: "6px",
                        borderRadius: "50%",
                        backgroundColor: "var(--cds-interactive-01)",
                      }}
                    />
                  )}
                </NavLink>
              )
            })}
          </div>
        </div>
      ))}
    </div>
  )
}

export default function App() {
  const [projects, setProjects] = useState<Project[]>([])
  const [pid, setPid] = useState(localStorage.getItem("migrator-project") || "")
  const [runs, setRuns] = useState<Run[]>([])
  const [rules, setRules] = useState<Data[]>([])
  const [message, setMessage] = useState("")
  const [ready, setReady] = useState(false)
  const [newOpen, setNewOpen] = useState(false)
  const [mobile, setMobile] = useState(false)
  const [name, setName] = useState("")
  const [root, setRoot] = useState("")
  const [config, setConfig] = useState("odoo-migrator.toml")
  const [saving, setSaving] = useState(false)
  const [remove, setRemove] = useState(false)
  const { resolvedTheme } = useTheme()

  const error = useCallback((e: unknown) => setMessage(e instanceof Error ? e.message : String(e)), [])

  const refresh = useCallback(async () => {
    const next = await api<Project[]>("/projects")
    setProjects(next)
    if (pid && next.some((p) => p.id === pid)) {
      setRuns(await api<Run[]>(`/projects/${pid}/runs`))
    } else {
      setPid(next[0]?.id || "")
      setRuns([])
    }
  }, [pid])

  useEffect(() => {
    void session()
      .then(async () => {
        setRules(await api<Data[]>("/rules"))
        setReady(true)
      })
      .catch(error)
  }, [error])

  useEffect(() => {
    if (!ready) return
    void refresh().catch(error)
    const timer = setInterval(() => void refresh().catch(error), 1000)
    return () => clearInterval(timer)
  }, [ready, refresh, error])

  useEffect(() => {
    localStorage.setItem("migrator-project", pid)
    setRuns([])
  }, [pid])

  useEffect(() => {
    const currentTheme = resolvedTheme === "dark" ? "g100" : "white"
    document.documentElement.setAttribute("data-carbon-theme", currentTheme)
  }, [resolvedTheme])

  const project = projects.find((p) => p.id === pid)

  async function addProject() {
    setSaving(true)
    try {
      const p = await api<Project>("/projects", { name, root, config_path: config })
      setPid(p.id)
      setNewOpen(false)
      setName("")
      setRoot("")
      setProjects((prev) => [p, ...prev])
    } catch (e) {
      error(e)
    } finally {
      setSaving(false)
    }
  }

  async function start(command: string, options: Data, preview_id?: string, workflow_step?: number) {
    try {
      const r = await api<Run>(`/projects/${pid}/runs`, {
        command,
        options,
        preview_id,
        workflow_step,
      })
      await refresh()
      return r
    } catch (e) {
      error(e)
    }
  }

  const active = runs.find((r) => ["running", "queued"].includes(r.state))
  const pathname = useLocation().pathname
  const currentNav = allNav.find(([path]) => path === pathname)
  const title = currentNav?.[1] || "Odoo Migrator"
  const carbonTheme = resolvedTheme === "dark" ? "g100" : "white"

  // Shared Add Project Modal Component
  const addProjectDialog = (
    <Modal
      open={newOpen}
      onRequestClose={() => setNewOpen(false)}
      modalHeading="Add local project"
      primaryButtonText="Add project"
      secondaryButtonText="Cancel"
      primaryButtonDisabled={!name.trim() || !root.trim() || saving}
      onRequestSubmit={() => void addProject()}
      size="md"
    >
      <div style={{ display: "flex", flexDirection: "column", gap: "0.875rem" }}>
        <TextField label="Project name" value={name} onChange={setName} />
        <PathField
          label="Project folder"
          value={root}
          onChange={(val) => {
            setRoot(val)
            if (!name && val) {
              const clean = val.replace(/[/\\]+$/, "")
              const parts = clean.split(/[/\\]/)
              setName(parts[parts.length - 1] || "")
            }
          }}
          help="Select your Odoo custom addons directory."
        />
        <TextField
          label="Configuration file"
          value={config}
          onChange={setConfig}
          help="Path relative to the project folder."
        />
        {message && (
          <div style={{ fontSize: "0.8125rem", color: "var(--cds-support-error)" }}>
            {message}
          </div>
        )}
      </div>
    </Modal>
  )

  // 1. Initial daemon connecting state
  if (!ready) {
    return (
      <Theme theme={carbonTheme}>
        <div style={{ minHeight: "100vh", display: "flex", alignItems: "center", justifyContent: "center" }}>
          <Empty title="Connecting to local daemon">
            Connecting to your local workspace runtime…
          </Empty>
        </div>
      </Theme>
    )
  }

  // 2. Focused onboarding screen when NO project is active
  if (!project) {
    return (
      <Theme theme={carbonTheme}>
        <div
          style={{
            minHeight: "100vh",
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            padding: "1.5rem",
            position: "relative",
          }}
        >
          {/* Top-right theme toggle */}
          <div style={{ position: "absolute", top: "1.5rem", right: "1.5rem" }}>
            <ThemeToggle />
          </div>

          <div style={{ width: "100%", maxWidth: "26rem" }}>
            {/* Logo & Intro */}
            <div style={{ textAlign: "center", marginBottom: "1.5rem", display: "flex", flexDirection: "column", alignItems: "center", gap: "0.5rem" }}>
              <div
                style={{
                  width: "2.5rem",
                  height: "2.5rem",
                  backgroundColor: "var(--cds-layer-accent-01)",
                  border: "1px solid var(--cds-border-subtle-01)",
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "center",
                  fontWeight: "bold",
                  fontFamily: "var(--app-font-mono)",
                }}
              >
                Ω
              </div>
              <h2 style={{ margin: 0, fontSize: "1.25rem", fontWeight: "bold" }}>
                Odoo Migrator
              </h2>
              <span style={{ fontSize: "0.8125rem", color: "var(--cds-text-secondary)" }}>
                Select or register a local Odoo addons project
              </span>
            </div>

            {/* Card */}
            <div
              className="panel-card"
              style={{
                padding: "1.5rem",
                display: "flex",
                flexDirection: "column",
                gap: "1rem",
              }}
            >
              {message && (
                <div
                  style={{
                    padding: "0.75rem",
                    backgroundColor: "var(--cds-layer-accent-01)",
                    borderLeft: "3px solid var(--cds-support-error)",
                    fontSize: "0.8125rem",
                    color: "var(--cds-support-error)",
                  }}
                >
                  {message}
                </div>
              )}

              {projects.length > 0 && (
                <div style={{ paddingBottom: "0.75rem", borderBottom: "1px solid var(--cds-border-subtle-01)" }}>
                  <label
                    htmlFor="onboarding-project-select"
                    style={{ fontSize: "0.75rem", color: "var(--cds-text-secondary)", display: "block", marginBottom: "0.35rem" }}
                  >
                    Open existing project
                  </label>
                  <select
                    id="onboarding-project-select"
                    aria-label="Current project"
                    value={pid}
                    onChange={(e) => setPid(e.target.value)}
                    className="cds--select-input"
                    style={{ fontSize: "0.8125rem", height: "2.25rem" }}
                  >
                    <option value="" disabled>
                      Select project
                    </option>
                    {projects.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.name}
                      </option>
                    ))}
                  </select>
                </div>
              )}

              <Button
                kind="primary"
                size="md"
                onClick={() => setNewOpen(true)}
                style={{ width: "100%", justifyContent: "center" }}
              >
                Add your first project
              </Button>
            </div>
          </div>

          {addProjectDialog}
        </div>
      </Theme>
    )
  }

  // 3. Full workspace desktop interface with sidebar once a project is active
  return (
    <Theme theme={carbonTheme}>
      <div className="app-shell">
        {/* Desktop Sidebar */}
        <aside className="app-sidebar">
          <div style={{ display: "flex", flexDirection: "column", gap: "1.25rem" }}>
            {/* Logo / Brand Header */}
            <div style={{ display: "flex", alignItems: "center", gap: "0.625rem", padding: "0 0.25rem" }}>
              <div
                style={{
                  width: "1.75rem",
                  height: "1.75rem",
                  backgroundColor: "var(--cds-layer-accent-01)",
                  border: "1px solid var(--cds-border-subtle-01)",
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "center",
                  fontWeight: "bold",
                  fontSize: "0.8125rem",
                  fontFamily: "var(--app-font-mono)",
                }}
              >
                Ω
              </div>
              <div>
                <h4 style={{ margin: 0, fontSize: "0.875rem", fontWeight: "bold" }}>
                  Odoo Migrator
                </h4>
                <span style={{ fontSize: "0.75rem", color: "var(--cds-text-secondary)", fontFamily: "var(--app-font-mono)" }}>
                  {migrationLabel(project)}
                </span>
              </div>
            </div>

            {/* Navigation Groups */}
            <Navigation />
          </div>

          {/* Sidebar Footer */}
          <div style={{ paddingTop: "0.75rem", borderTop: "1px solid var(--cds-border-subtle-01)", display: "flex", justifyContent: "space-between", alignItems: "center" }}>
            <div style={{ display: "flex", alignItems: "center", gap: "0.35rem" }}>
              <span
                style={{
                  width: "8px",
                  height: "8px",
                  borderRadius: "50%",
                  backgroundColor: active ? "var(--cds-support-warning)" : ready ? "var(--cds-support-success)" : "var(--cds-border-subtle-01)",
                }}
              />
              <span style={{ fontSize: "0.75rem", color: "var(--cds-text-secondary)", fontFamily: "var(--app-font-mono)" }}>
                {active ? "Running scan" : "Engine ready"}
              </span>
            </div>
            <Tag type="cool-gray" size="sm" style={{ margin: 0 }}>
              Local
            </Tag>
          </div>
        </aside>

        {/* Main Workspace Area */}
        <div className="app-main">
          {/* Top Command Bar */}
          <header className="app-header">
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: "0.75rem" }}>
              {/* Left: Mobile trigger & Project Selector */}
              <div style={{ display: "flex", alignItems: "center", gap: "0.75rem", flex: 1, minWidth: 0 }}>
                <Button
                  className="mobile-menu-btn"
                  kind="ghost"
                  size="sm"
                  onClick={() => setMobile(true)}
                >
                  Menu
                </Button>

                <div style={{ display: "flex", alignItems: "center", gap: "0.5rem", maxWidth: "20rem", flex: 1 }}>
                  <select
                    id="top-bar-project-select"
                    aria-label="Current project"
                    value={pid}
                    onChange={(e) => setPid(e.target.value)}
                    className="cds--select-input"
                    style={{ fontSize: "0.8125rem", height: "2rem", flex: 1 }}
                  >
                    <option value="" disabled>
                      Select project
                    </option>
                    {projects.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.name}
                      </option>
                    ))}
                  </select>

                  <Button
                    size="sm"
                    kind="tertiary"
                    onClick={() => setNewOpen(true)}
                    style={{ flexShrink: 0 }}
                  >
                    Add project
                  </Button>
                </div>
              </div>

              {/* Right: Active Status & Theme mode */}
              <div style={{ display: "flex", alignItems: "center", gap: "0.75rem" }}>
                {active && <Status value={runOutcome(active).label} />}
                <ThemeToggle />
              </div>
            </div>
          </header>

          {/* Page Content Container */}
          <main className="app-content">
            <div style={{ display: "flex", flexDirection: "column", gap: "0.875rem" }}>
              {/* View Sub-Header */}
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", flexWrap: "wrap", gap: "0.5rem" }}>
                <div>
                  <div style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
                    <h2 style={{ margin: 0, fontSize: "1.25rem", fontWeight: "bold" }}>
                      {title}
                    </h2>
                    <Tag type="cool-gray" size="sm" style={{ margin: 0 }}>
                      {project.name} · {migrationLabel(project)}
                    </Tag>
                  </div>
                  <div style={{ fontSize: "0.75rem", color: "var(--cds-text-secondary)", marginTop: "0.25rem" }}>
                    {project.root}
                  </div>
                </div>

                {title === "Project Settings" && (
                  <Button
                    kind="danger--ghost"
                    size="sm"
                    onClick={() => setRemove(true)}
                  >
                    Remove project
                  </Button>
                )}
              </div>

              {/* Error Message Toast/Banner */}
              {message && (
                <div
                  style={{
                    padding: "0.75rem",
                    backgroundColor: "var(--cds-layer-accent-01)",
                    borderLeft: "3px solid var(--cds-support-error)",
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "center",
                  }}
                >
                  <div>
                    <div style={{ fontSize: "0.8125rem", fontWeight: 600, color: "var(--cds-support-error)" }}>
                      Action could not complete
                    </div>
                    <div style={{ fontSize: "0.8125rem", color: "var(--cds-text-primary)" }}>
                      {message}
                    </div>
                  </div>
                  <Button size="sm" kind="ghost" onClick={() => setMessage("")}>
                    Dismiss
                  </Button>
                </div>
              )}

              <Context.Provider value={{ project, projects, runs, rules, refresh, error, start }}>
                <Routes>
                  <Route path="/" element={<Dashboard />} />
                  <Route path="/workflow" element={<Workflow />} />
                  <Route path="/scan" element={<Operation command="scan" />} />
                  <Route path="/fixes" element={<Operation command="fix" />} />
                  <Route path="/validation" element={<Operation command="validate" />} />
                  <Route path="/reports" element={<Reports />} />
                  <Route path="/settings" element={<Settings />} />
                  <Route path="/runs" element={<Runs />} />
                  <Route path="/baselines" element={<Baselines />} />
                  <Route path="/environment" element={<Environment />} />
                  <Route
                    path="*"
                    element={
                      <Empty title="Page not found">
                        Return to <Link to="/">dashboard</Link>
                      </Empty>
                    }
                  />
                </Routes>
              </Context.Provider>
            </div>
          </main>
        </div>

        {/* Mobile Navigation Modal */}
        <Modal
          open={mobile}
          onRequestClose={() => setMobile(false)}
          modalHeading="Navigation menu"
          passiveModal
          size="sm"
          role="dialog"
          aria-label="Navigation menu"
        >
          <Navigation close={() => setMobile(false)} />
        </Modal>

        {addProjectDialog}

        {/* Remove Project Modal */}
        <Modal
          open={remove}
          onRequestClose={() => setRemove(false)}
          modalHeading="Remove project from workspace?"
          primaryButtonText="Remove"
          secondaryButtonText="Cancel"
          danger
          onRequestSubmit={() =>
            void api("/projects/" + pid, undefined, "DELETE")
              .then(async () => {
                setRemove(false)
                setPid("")
                await refresh()
              })
              .catch(error)
          }
          size="sm"
        >
          <span style={{ fontSize: "0.8125rem", color: "var(--cds-text-secondary)" }}>
            Your source files, repository history, and saved configuration on disk will remain untouched.
          </span>
        </Modal>
      </div>
    </Theme>
  )
}

function Dashboard() {
  const { runs, rules, error, project } = useApp()
  const scan = runs.find((r) => r.command === "scan" && ["completed", "failed"].includes(r.state))
  const doctorRun = runs.find((r) => r.command === "doctor")
  const indexRun = runs.find((r) => r.command === "index")
  const fixRun = runs.find((r) => r.command === "fix")
  const validateRun = runs.find((r) => r.command === "validate")
  const [data, setData] = useState<Data>()
  const [modalRun, setModalRun] = useState<Run>()

  useEffect(() => {
    setData(undefined)
    if (scan)
      void api<Run>("/runs/" + scan.id)
        .then((r) => setData(r.result?.report))
        .catch(error)
  }, [scan?.id, project.id, error])

  const summary = data?.summary || {}
  const confirmedBlockers = summary.confirmed_blockers ?? (scan ? 0 : null)
  const activeFindings = summary.total_active ?? (scan ? 0 : null)
  const step = project.workflow?.step || 0

  // Decision-oriented next action recommendation logic
  let nextAction: {
    title: string
    desc: string
    label: string
    link: string
    kind: "info" | "warning" | "error" | "success"
  } = {
    title: "Run initial static scan",
    desc: "Scan your custom addons to uncover breaking changes, deprecated APIs, and migration blockers.",
    label: "Start scan",
    link: "/scan",
    kind: "info",
  }

  if (!scan) {
    nextAction = {
      title: "Initial migration scan required",
      desc: "No scan has been completed yet. Run your first analysis to evaluate breaking changes and blocker count.",
      label: "Run initial scan",
      link: "/scan",
      kind: "warning",
    }
  } else if (confirmedBlockers && confirmedBlockers > 0) {
    nextAction = {
      title: `${confirmedBlockers} Confirmed migration blockers detected`,
      desc: "Your code contains symbols or patterns officially removed or modified in target Odoo. Inspect blockers or preview safe codemods.",
      label: "Review blockers in Findings",
      link: "/scan",
      kind: "error",
    }
  } else if (fixRun && !fixRun.applied && (fixRun.result?.diffs?.length || 0) > 0) {
    nextAction = {
      title: "Safe codemods preview ready for review",
      desc: `A fix preview has proposed patches across ${fixRun.result?.diffs?.length} files. Review the line-by-line diffs before applying.`,
      label: "Review proposed diffs",
      link: "/fixes",
      kind: "info",
    }
  } else if (!validateRun || validateRun.state !== "completed") {
    nextAction = {
      title: "Validate syntax and imports",
      desc: "Run project validation to verify Python AST syntax, manifest sanity, and idempotence.",
      label: "Run validation",
      link: "/validation",
      kind: "info",
    }
  } else {
    nextAction = {
      title: "Review audit reports & compare baselines",
      desc: "Migration stages have been executed. Audit saved reports or compare against a baseline before deploying.",
      label: "Inspect reports",
      link: "/reports",
      kind: "success",
    }
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "1.25rem" }}>
      {/* 1. Page Header with Project Context & Versioning */}
      <PageHeader
        title="Migration Overview"
        subtitle={
          <span>
            Target transition: <strong>Odoo {migrationLabel(project)}</strong>
            {scan && ` · Last scan: ${new Date(scan.created_at).toLocaleString()}`}
          </span>
        }
        tags={
          <>
            <Tag type={scan ? toneTag(runOutcome(scan).tone) : "cool-gray"} size="sm">
              {scan ? runOutcome(scan).label : "Not scanned"}
            </Tag>
            <Tag type="cool-gray" size="sm">
              Coverage: {data?.target_index_coverage || "Symbol index active"}
            </Tag>
          </>
        }
        actions={
          <div style={{ display: "flex", gap: "0.5rem" }}>
            <Link to="/scan" className="cds--btn cds--btn--sm cds--btn--primary" style={{ textDecoration: "none" }}>
              Run scan
            </Link>
            <Link to="/workflow" className="cds--btn cds--btn--sm cds--btn--tertiary" style={{ textDecoration: "none" }}>
              {project.workflow?.step ? `Resume workflow (Stage ${step + 1})` : "Start guided workflow"}
            </Link>
          </div>
        }
      />

      {/* 2. Decision-Oriented Recommended Next Action Banner */}
      <ActionBanner
        kind={nextAction.kind}
        title={nextAction.title}
        description={nextAction.desc}
        actionLink={
          <Link
            to={nextAction.link}
            className={`cds--btn cds--btn--sm ${nextAction.kind === "error" ? "cds--btn--danger" : "cds--btn--primary"}`}
            style={{ textDecoration: "none" }}
          >
            {nextAction.label} →
          </Link>
        }
      />

      {/* 3. Triage Matrix - Migration Readiness Core Metrics */}
      <div>
        <SectionHeader
          title="Migration Readiness & Triage"
          description="Classification of findings identified in the analyzed custom addons."
        />
        <div className="stat-grid">
          {[
            ["confirmed_blockers", "Confirmed blockers", "danger", "Must be resolved before runtime"],
            ["total_active", "Active findings", "warning", "Total actionable findings in scope"],
            ["high_confidence_review", "High-confidence review", "neutral", "Probable breaking changes"],
            ["total_waived", "Waived findings", "neutral", "Suppressed via active baseline"],
          ].map(([key, label, status, subtext]) => (
            <StatTile
              key={key}
              label={label}
              value={scan ? summary[key] ?? 0 : "—"}
              status={status as "neutral" | "danger" | "warning"}
              subtext={subtext}
              onClick={key === "confirmed_blockers" && confirmedBlockers ? () => window.location.assign("/scan") : undefined}
            />
          ))}
        </div>
      </div>

      {/* 4. Two Columns: Pipeline Progress & Environment Preflight */}
      <div
        style={{
          display: "grid",
          gridTemplateColumns: "repeat(auto-fit, minmax(320px, 1fr))",
          gap: "1.25rem",
        }}
      >
        {/* Guided Workflow Progress Summary */}
        <Panel
          title="Guided Pipeline Progress"
          subtitle={`Stage ${Math.min(step + 1, 7)} of 7`}
          badge={
            <Tag type={step >= 6 ? "green" : "cool-gray"} size="sm" style={{ margin: 0 }}>
              {step >= 6 ? "Completed" : "In Progress"}
            </Tag>
          }
          actions={
            <Link to="/workflow" className="cds--btn cds--btn--sm cds--btn--tertiary" style={{ textDecoration: "none" }}>
              Open workflow →
            </Link>
          }
        >
          <div style={{ display: "flex", flexDirection: "column", gap: "0.5rem" }}>
            {[
              ["Configure", "Project paths & target Odoo version", 0],
              ["Doctor", "Python dependencies & environment health", 1],
              ["Target Index", "Target upstream Odoo symbol definitions", 2],
              ["Scan", "Full static analysis & blocker triage", 3],
              ["Review & Fix", "Safe mechanical codemod previews & diffs", 4],
              ["Validate", "Syntax, manifest, and idempotence verify", 5],
              ["Final Report", "Audit reports & baseline delta comparison", 6],
            ].map(([name, desc, idx]) => {
              const isPast = step > (idx as number)
              const isCurrent = step === idx
              return (
                <div
                  key={name as string}
                  style={{
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "center",
                    padding: "0.5rem 0.75rem",
                    backgroundColor: isCurrent ? "var(--cds-layer-accent-01)" : "var(--cds-layer-01)",
                    border: `1px solid ${isCurrent ? "var(--cds-interactive-01)" : "var(--cds-border-subtle-01)"}`,
                  }}
                >
                  <div style={{ minWidth: 0, flex: 1, marginRight: "0.5rem" }}>
                    <div style={{ fontSize: "0.8125rem", fontWeight: isCurrent ? 600 : 500, color: "var(--cds-text-primary)" }}>
                      {idx as number + 1}. {name}
                    </div>
                    <div style={{ fontSize: "0.75rem", color: "var(--cds-text-secondary)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                      {desc}
                    </div>
                  </div>
                  <Tag type={isPast ? "green" : isCurrent ? "blue" : "cool-gray"} size="sm" style={{ margin: 0 }}>
                    {isPast ? "Done" : isCurrent ? "Active" : "Pending"}
                  </Tag>
                </div>
              )
            })}
          </div>
        </Panel>

        {/* Environment Readiness Scope (Strictly separated from Migration Readiness) */}
        <Panel
          title="Environment Readiness"
          subtitle="Preflight tooling & upstream source health"
          badge={
            <Tag type="cool-gray" size="sm" style={{ margin: 0 }}>
              Independent from code findings
            </Tag>
          }
          actions={
            <Link to="/environment" className="cds--btn cds--btn--sm cds--btn--tertiary" style={{ textDecoration: "none" }}>
              Inspect environment
            </Link>
          }
        >
          <div style={{ display: "flex", flexDirection: "column", gap: "0.75rem" }}>
            <span style={{ fontSize: "0.8125rem", color: "var(--cds-text-secondary)", lineHeight: 1.4 }}>
              Environment readiness confirms local execution capability. Passing environment checks does <strong>not</strong> clear migration blockers in your custom code.
            </span>

            <div style={{ display: "flex", flexDirection: "column", gap: "0.35rem" }}>
              {[
                { name: "Python runtime & dependencies (Doctor)", run: doctorRun, cmd: "doctor" },
                { name: "Target Odoo symbol definitions (Index)", run: indexRun, cmd: "index" },
                { name: "Source syntax & import sanity (Validate)", run: validateRun, cmd: "validate" },
              ].map((item) => (
                <div
                  key={item.cmd}
                  style={{
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "center",
                    padding: "0.5rem 0.625rem",
                    backgroundColor: "var(--cds-layer-accent-01)",
                    border: "1px solid var(--cds-border-subtle-01)",
                  }}
                >
                  <span style={{ fontSize: "0.8125rem", fontWeight: 500, color: "var(--cds-text-primary)" }}>
                    {item.name}
                  </span>
                  {item.run ? (
                    <Status value={item.run.state} />
                  ) : (
                    <span style={{ fontSize: "0.75rem", color: "var(--cds-text-secondary)" }}>Not checked</span>
                  )}
                </div>
              ))}
            </div>

            <div style={{ paddingTop: "0.25rem" }}>
              <Link to="/environment" className="cds--btn cds--btn--sm cds--btn--ghost" style={{ textDecoration: "none" }}>
                Run environment preflight checks →
              </Link>
            </div>
          </div>
        </Panel>
      </div>

      {/* 5. Secondary Activity: Recent Operations History */}
      <Panel
        title="Recent operations"
        subtitle="Audit log of background CLI invocations for this project"
        actions={
          <Link to="/runs" className="cds--btn cds--btn--sm cds--btn--tertiary" style={{ textDecoration: "none" }}>
            View all {runs.length} runs
          </Link>
        }
      >
        {runs.length ? (
          <RunList
            runs={runs.slice(0, 5)}
            onSelect={(r) => setModalRun(r)}
          />
        ) : (
          <Empty title="No operations recorded">
            Operations executed via the workbench or guided workflow will appear here with execution timestamps and exit codes.
          </Empty>
        )}
      </Panel>

      {/* Focused Run Detail Modal */}
      <Modal
        open={Boolean(modalRun)}
        onRequestClose={() => setModalRun(undefined)}
        modalHeading={modalRun ? `${modalRun.command} execution details` : "Execution details"}
        passiveModal
        size="lg"
      >
        {modalRun && <RunView run={modalRun} rules={rules} />}
      </Modal>
    </div>
  )
}

function RunList({
  runs,
  onSelect,
}: {
  runs: Run[]
  onSelect?: (r: Run) => void
}) {
  const { refresh, error } = useApp()

  return (
    <TableContainer style={{ padding: 0 }}>
      <Table size="sm" useZebraStyles>
        <TableHead>
          <TableRow>
            {["Operation", "Started", "Status", "Exit", ""].map((s) => (
              <TableHeader key={s} style={{ fontSize: "0.75rem", textTransform: "none" }}>
                {s}
              </TableHeader>
            ))}
          </TableRow>
        </TableHead>
        <TableBody>
          {runs.map((r) => (
            <TableRow key={r.id}>
              <TableCell style={{ verticalAlign: "middle" }}>
                <span style={{ fontSize: "0.8125rem", fontWeight: 600, fontFamily: "var(--app-font-mono)", color: "var(--cds-text-primary)" }}>
                  {r.command}
                </span>
              </TableCell>
              <TableCell style={{ verticalAlign: "middle", fontSize: "0.75rem", color: "var(--cds-text-secondary)" }}>
                {new Date(r.created_at).toLocaleString()}
              </TableCell>
              <TableCell style={{ verticalAlign: "middle" }}>
                <Status value={runOutcome(r).label} />
              </TableCell>
              <TableCell style={{ verticalAlign: "middle", fontSize: "0.75rem", fontFamily: "var(--app-font-mono)", color: "var(--cds-text-secondary)" }}>
                {r.exit_code !== undefined ? `exit ${r.exit_code}` : "—"}
              </TableCell>
              <TableCell style={{ verticalAlign: "middle", textAlign: "right" }}>
                <div style={{ display: "flex", justifyContent: "flex-end", gap: "0.35rem" }}>
                  {onSelect ? (
                    <Button size="sm" kind="tertiary" onClick={() => onSelect(r)}>
                      View
                    </Button>
                  ) : (
                    <Link to="/runs" className="cds--btn cds--btn--sm cds--btn--tertiary" style={{ textDecoration: "none" }}>
                      View runs
                    </Link>
                  )}
                  {r.state === "queued" && (
                    <Button
                      size="sm"
                      kind="danger--ghost"
                      onClick={() =>
                        void api("/runs/" + r.id, undefined, "DELETE")
                          .then(refresh)
                          .catch(error)
                      }
                    >
                      Cancel
                    </Button>
                  )}
                </div>
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </TableContainer>
  )
}

function Runs() {
  const { runs, rules, error, project } = useApp()
  const [selected, setSelected] = useState("")
  const [detail, setDetail] = useState<Run>()
  const [modalOpen, setModalOpen] = useState(false)
  const state = runs.find((r) => r.id === selected)?.state

  useEffect(() => {
    setSelected("")
    setDetail(undefined)
    setModalOpen(false)
  }, [project.id])

  useEffect(() => {
    if (!selected) return
    const load = () =>
      api<Run>("/runs/" + selected)
        .then((r) => {
          setDetail(r)
          setModalOpen(true)
        })
        .catch(error)
    void load()
    const t = setInterval(() => {
      if (["queued", "running"].includes(state || "")) void load()
    }, 1000)
    return () => clearInterval(t)
  }, [selected, state, error])

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "0.875rem" }}>
      <PageHeader
        title="Operation History"
        subtitle="Chronological audit log of all scans, fix previews, applications, and validations."
      />
      <Panel
        title="Recorded runs"
        badge={
          <Tag type="cool-gray" size="sm" style={{ margin: 0 }}>
            {runs.length} runs
          </Tag>
        }
      >
        {runs.length ? (
          <RunList
            runs={runs}
            onSelect={(r) => {
              setSelected(r.id)
              setModalOpen(true)
            }}
          />
        ) : (
          <Empty title="No operations recorded">No operations yet.</Empty>
        )}
      </Panel>

      {/* Focused Modal Dialog so user NEVER has to scroll down to view run details! */}
      <Modal
        open={modalOpen && Boolean(detail)}
        onRequestClose={() => {
          setModalOpen(false)
          setSelected("")
        }}
        modalHeading={detail ? `${detail.command} execution details` : "Execution details"}
        passiveModal
        size="lg"
      >
        {detail && <RunView run={detail} rules={rules} />}
      </Modal>
    </div>
  )
}

function Environment() {
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "0.875rem" }}>
      <PageHeader
        title="Environment & Diagnostics"
        subtitle="Validate host tooling prerequisites, target Odoo version symbols index, and migration rule registry."
      />
      <Tabs>
        <TabList aria-label="Environment tools" style={{ marginBottom: "0.875rem" }}>
          <Tab>Doctor</Tab>
          <Tab>Target Index</Tab>
          <Tab>Rule Reference</Tab>
        </TabList>
        <TabPanels>
          <TabPanel>
            <Operation command="doctor" />
          </TabPanel>
          <TabPanel>
            <Operation command="index" />
          </TabPanel>
          <TabPanel>
            <Operation command="explain" />
          </TabPanel>
        </TabPanels>
      </Tabs>
    </div>
  )
}

function Baselines() {
  const { project, error } = useApp()
  const [path, setPath] = useState("")
  const [baseline, setBaseline] = useState<Data>()

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "0.875rem" }}>
      <PageHeader
        title="Baseline Management"
        subtitle="Generate and inspect baseline files to suppress known legacy debt or manage migration waivers."
      />
      <Operation command="baseline" />
      <Panel title="Inspect a baseline">
        <PathField
          pid={project.id}
          label="Baseline path"
          value={path}
          onChange={setPath}
          help="Open a saved baseline JSON file to inspect active waivers."
        />
        <div style={{ paddingTop: "0.25rem" }}>
          <Button
            size="sm"
            kind="tertiary"
            disabled={!path}
            onClick={() =>
              void api(`/projects/${project.id}/baseline?path=${encodeURIComponent(path)}`)
                .then(setBaseline)
                .catch(error)
            }
          >
            Open baseline
          </Button>
        </div>
        {baseline && (
          <div style={{ paddingTop: "0.5rem" }}>
            <DataTable
              rows={baseline.entries}
              columns={[
                ["rule_id", "Rule"],
                ["file_path", "File"],
                ["reason", "Reason"],
              ]}
            />
          </div>
        )}
        <div style={{ paddingTop: "0.5rem" }}>
          <Link to="/scan" className="cds--btn cds--btn--sm cds--btn--ghost" style={{ textDecoration: "none" }}>
            Use a baseline in a scan →
          </Link>
        </div>
      </Panel>
    </div>
  )
}
