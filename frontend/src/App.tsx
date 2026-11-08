import { useCallback, useEffect, useState } from "react"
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
import { DataTable, Empty, Panel, PathField, Status, StatTile, TextField } from "./ui"
import { Operation } from "./Operations"
import { Settings } from "./Settings"
import { Reports } from "./Reports"
import { Workflow } from "./Workflow"
import { RunView } from "./RunView"

type NavEntry = [string, string]
type NavGroup = { group: string; items: NavEntry[] }

const navItems: NavGroup[] = [
  { group: "Workflow", items: [["/", "Dashboard"], ["/workflow", "Guided Workflow"]] },
  { group: "Remediation", items: [["/scan", "Scan & Findings"], ["/fixes", "Fixes & Diff"], ["/validation", "Validation"]] },
  { group: "Audit", items: [["/reports", "Reports"], ["/baselines", "Baselines"], ["/runs", "Runs"]] },
  { group: "Settings", items: [["/environment", "Environment"], ["/settings", "Project Settings"]] },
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
    <div style={{ display: "flex", flexDirection: "column", gap: "1rem" }}>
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
            {group.items.map(([path, title]) => {
              const active = location.pathname === path
              return (
                <NavLink
                  key={path}
                  to={path}
                  onClick={close}
                  className={`nav-link-btn ${active ? "is-active" : ""}`}
                >
                  <span>{title}</span>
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
      <div style={{ display: "flex", flexDirection: "column", gap: "1rem" }}>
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

              {/* If existing projects are available, allow quick select */}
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

              {/* Primary action to add project */}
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
            <div style={{ display: "flex", alignItems: "center", gap: "0.625rem", padding: "0 0.5rem" }}>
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
                  v14 → v19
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
                {active && <Status value={active.state} />}
                <ThemeToggle />
              </div>
            </div>
          </header>

          {/* Page Content Container */}
          <main className="app-content">
            <div style={{ display: "flex", flexDirection: "column", gap: "1rem" }}>
              {/* View Sub-Header */}
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", flexWrap: "wrap", gap: "0.5rem" }}>
                <div>
                  <div style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
                    <h2 style={{ margin: 0, fontSize: "1.25rem", fontWeight: "bold" }}>
                      {title}
                    </h2>
                    <Tag type="cool-gray" size="sm" style={{ margin: 0 }}>
                      {project.name}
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
  const { runs, error, project } = useApp()
  const scan = runs.find((r) => r.command === "scan" && r.state === "completed")
  const [data, setData] = useState<Data>()

  useEffect(() => {
    setData(undefined)
    if (scan)
      void api<Run>("/runs/" + scan.id)
        .then((r) => setData(r.result?.report))
        .catch(error)
  }, [scan?.id, project.id, error])

  const summary = data?.summary || {}

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "1rem" }}>
      {/* Primary Action & Target Header */}
      <Panel
        title="Migration overview"
        subtitle={
          scan
            ? `Last scan: ${new Date(scan.created_at).toLocaleString()}`
            : "Not scanned yet"
        }
        actions={
          <div style={{ display: "flex", gap: "0.5rem" }}>
            <Link to="/scan" className="cds--btn cds--btn--sm cds--btn--primary" style={{ textDecoration: "none" }}>
              Start scan
            </Link>
            <Link to="/workflow" className="cds--btn cds--btn--sm cds--btn--tertiary" style={{ textDecoration: "none" }}>
              {project.workflow?.step ? "Resume workflow" : "Start guided workflow"}
            </Link>
          </div>
        }
      >
        {scan ? (
          <div style={{ display: "flex", flexDirection: "column", gap: "0.75rem" }}>
            <div
              style={{
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
                padding: "0.75rem",
                backgroundColor: "var(--cds-layer-accent-01)",
                border: "1px solid var(--cds-border-subtle-01)",
                flexWrap: "wrap",
                gap: "0.75rem",
              }}
            >
              <div style={{ display: "flex", alignItems: "center", gap: "1rem" }}>
                <div>
                  <div style={{ fontSize: "0.75rem", color: "var(--cds-text-secondary)" }}>
                    Target transition
                  </div>
                  <div style={{ fontSize: "0.875rem", fontWeight: 600, fontFamily: "var(--app-font-mono)", color: "var(--cds-text-primary)" }}>
                    Odoo {data?.migration?.from} → {data?.migration?.to}
                  </div>
                </div>
                <div style={{ width: "1px", height: "2rem", backgroundColor: "var(--cds-border-subtle-01)" }} />
                <div>
                  <div style={{ fontSize: "0.75rem", color: "var(--cds-text-secondary)" }}>
                    Target symbol coverage
                  </div>
                  <Tag type="cool-gray" size="sm" style={{ margin: 0 }}>
                    {data?.target_index_coverage || "unknown"}
                  </Tag>
                </div>
              </div>
              <span style={{ fontSize: "0.75rem", color: "var(--cds-text-secondary)" }}>
                Last scan: {new Date(scan.created_at).toLocaleString()}
              </span>
            </div>

            <span style={{ fontSize: "0.75rem", color: "var(--cds-text-secondary)" }}>
              Findings are static analysis results, not a guarantee of runtime compatibility.
            </span>
          </div>
        ) : (
          <Empty
            title="No scan data available"
            action={
              <Link to="/scan" className="cds--btn cds--btn--sm cds--btn--primary" style={{ textDecoration: "none" }}>
                Run initial scan
              </Link>
            }
          >
            Run your first scan to see a migration overview.
          </Empty>
        )}
      </Panel>

      {/* Triage Matrix */}
      <div>
        <div
          style={{
            fontSize: "0.75rem",
            fontWeight: 600,
            color: "var(--cds-text-secondary)",
            marginBottom: "0.5rem",
          }}
        >
          Analysis triage
        </div>
        <div className="stat-grid">
          {[
            ["confirmed_blockers", "Confirmed blockers", "danger"],
            ["total_active", "Active findings", "warning"],
            ["high_confidence_review", "High-confidence review", "neutral"],
            ["total_waived", "Waived findings", "neutral"],
          ].map(([key, label, status]) => (
            <StatTile
              key={key}
              label={label}
              value={scan ? summary[key] ?? 0 : "—"}
              status={status as "neutral" | "danger" | "warning"}
            />
          ))}
        </div>
      </div>

      {/* Two Columns: Environment Preflight & Quick Actions */}
      <div
        style={{
          display: "grid",
          gridTemplateColumns: "repeat(auto-fit, minmax(320px, 1fr))",
          gap: "1rem",
        }}
      >
        {/* Environment Readiness */}
        <Panel
          title="Environment readiness"
          subtitle="Pre-flight diagnostic status"
          actions={
            <Link to="/environment" className="cds--btn cds--btn--sm cds--btn--tertiary" style={{ textDecoration: "none" }}>
              Inspect environment
            </Link>
          }
        >
          <div style={{ display: "flex", flexDirection: "column", gap: "0.5rem" }}>
            {["doctor", "index", "validate"].map((cmd) => {
              const r = runs.find((item) => item.command === cmd)
              return (
                <div
                  key={cmd}
                  style={{
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "center",
                    padding: "0.625rem 0.75rem",
                    backgroundColor: "var(--cds-layer-accent-01)",
                    border: "1px solid var(--cds-border-subtle-01)",
                  }}
                >
                  <div style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
                    <span style={{ fontSize: "0.8125rem", fontWeight: 600, color: "var(--cds-text-primary)" }}>
                      {cmd}
                    </span>
                    <span style={{ fontSize: "0.75rem", color: "var(--cds-text-secondary)" }}>
                      {cmd === "doctor"
                        ? "Local environment health"
                        : cmd === "index"
                        ? "Target source symbol index"
                        : "Post-fix validation suite"}
                    </span>
                  </div>
                  {r ? <Status value={r.state} /> : <span style={{ fontSize: "0.75rem", color: "var(--cds-text-secondary)" }}>Not run</span>}
                </div>
              )
            })}
          </div>
        </Panel>

        {/* Quick Workflow Guide */}
        <Panel
          title="Remediation path"
          subtitle="Recommended next actions"
        >
          <div style={{ display: "flex", flexDirection: "column", gap: "0.5rem" }}>
            <div
              style={{
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
                padding: "0.625rem 0.75rem",
                backgroundColor: "var(--cds-layer-accent-01)",
                border: "1px solid var(--cds-border-subtle-01)",
              }}
            >
              <div>
                <div style={{ fontSize: "0.8125rem", fontWeight: 600, color: "var(--cds-text-primary)" }}>
                  1. Scan addons
                </div>
                <div style={{ fontSize: "0.75rem", color: "var(--cds-text-secondary)" }}>
                  Detect version-breaking API calls & deprecated XML tags
                </div>
              </div>
              <Link to="/scan" className="cds--btn cds--btn--sm cds--btn--ghost" style={{ textDecoration: "none" }}>
                Scan →
              </Link>
            </div>

            <div
              style={{
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
                padding: "0.625rem 0.75rem",
                backgroundColor: "var(--cds-layer-accent-01)",
                border: "1px solid var(--cds-border-subtle-01)",
              }}
            >
              <div>
                <div style={{ fontSize: "0.8125rem", fontWeight: 600, color: "var(--cds-text-primary)" }}>
                  2. Review & apply codemods
                </div>
                <div style={{ fontSize: "0.75rem", color: "var(--cds-text-secondary)" }}>
                  Preview unified diffs and apply safe mechanical patches
                </div>
              </div>
              <Link to="/fixes" className="cds--btn cds--btn--sm cds--btn--ghost" style={{ textDecoration: "none" }}>
                Fixes →
              </Link>
            </div>

            <div
              style={{
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
                padding: "0.625rem 0.75rem",
                backgroundColor: "var(--cds-layer-accent-01)",
                border: "1px solid var(--cds-border-subtle-01)",
              }}
            >
              <div>
                <div style={{ fontSize: "0.8125rem", fontWeight: 600, color: "var(--cds-text-primary)" }}>
                  3. Validate idempotence
                </div>
                <div style={{ fontSize: "0.75rem", color: "var(--cds-text-secondary)" }}>
                  Confirm clean syntax and zero remaining mechanical fixes
                </div>
              </div>
              <Link to="/validation" className="cds--btn cds--btn--sm cds--btn--ghost" style={{ textDecoration: "none" }}>
                Validate →
              </Link>
            </div>
          </div>
        </Panel>
      </div>

      {/* Recent Operations Log */}
      <Panel
        title="Recent operations"
        subtitle="Execution history"
        actions={
          <Link to="/runs" className="cds--btn cds--btn--sm cds--btn--tertiary" style={{ textDecoration: "none" }}>
            All runs
          </Link>
        }
      >
        {runs.length ? (
          <RunList runs={runs.slice(0, 6)} />
        ) : (
          <Empty title="No operations executed">
            Your operations will appear here.
          </Empty>
        )}
      </Panel>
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
                <Status value={r.state} />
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
  const state = runs.find((r) => r.id === selected)?.state

  useEffect(() => {
    setSelected("")
    setDetail(undefined)
  }, [project.id])

  useEffect(() => {
    if (!selected) return
    const load = () => api<Run>("/runs/" + selected).then(setDetail).catch(error)
    void load()
    const t = setInterval(() => {
      if (["queued", "running"].includes(state || "")) void load()
    }, 1000)
    return () => clearInterval(t)
  }, [selected, state, error])

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "1rem" }}>
      <Panel
        title="Operation history"
        badge={
          <Tag type="cool-gray" size="sm" style={{ margin: 0 }}>
            {runs.length} runs
          </Tag>
        }
      >
        {runs.length ? (
          <RunList runs={runs} onSelect={(r) => setSelected(r.id)} />
        ) : (
          <Empty title="No operations recorded">No operations yet.</Empty>
        )}
      </Panel>
      {detail && <RunView run={detail} rules={rules} />}
    </div>
  )
}

function Environment() {
  return (
    <Tabs>
      <TabList aria-label="Environment tools" style={{ marginBottom: "1rem" }}>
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
  )
}

function Baselines() {
  const { project, error } = useApp()
  const [path, setPath] = useState("")
  const [baseline, setBaseline] = useState<Data>()

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "1rem" }}>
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
