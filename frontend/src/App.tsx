import { useCallback, useEffect, useState, type ReactNode } from "react"
import { useTheme } from "next-themes"
import { Link, Navigate, NavLink, Route, Routes, useLocation, useNavigate } from "react-router-dom"
import {
  Button,
  Checkbox,
  ComposedModal,
  Modal,
  ModalBody,
  ModalHeader,
  Tag,
  Theme,
} from "./ds"
import { api, session, type Data, type Project, type Run } from "./api"
import { Context } from "./context"
import { Empty, SelectField, Status } from "./ui"
import { Operation } from "./Operations"
import { Settings } from "./Settings"
import { Reports } from "./Reports"
import { OnboardingWizard } from "./OnboardingWizard"
import { PipelineBar } from "./PipelineBar"
import { runOutcome } from "./presentation"
import {
  Code,
  Document,
  Moon,
  Settings as SettingsIcon,
  Sun,
  Tools,
} from "./icons"

type NavEntry = [string, string, ReactNode]
type NavGroup = { group: string; items: NavEntry[] }

const navItems: NavGroup[] = [
  {
    group: "Upgrade",
    items: [
      ["/scan", "1. Scan", <Code size={16} />],
      ["/fixes", "2. Preview & Fix", <Tools size={16} />],
      ["/reports", "3. Reports & Ignored", <Document size={16} />],
    ],
  },
  {
    group: "Workspace",
    items: [
      ["/settings", "Settings", <SettingsIcon size={16} />],
    ],
  },
]

function BrandMark({ size = 24 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" aria-hidden="true" style={{ flexShrink: 0 }}>
      <rect x="1" y="1" width="22" height="22" rx="6" fill="#2b1826" stroke="#6b3a5f" strokeWidth="1.2" />
      <path d="M7.5 11.2L12 6.8L16.5 11.2" stroke="#d594c4" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" />
      <path d="M7.5 16.2L12 11.8L16.5 16.2" stroke="#b36ba1" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  )
}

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
        renderIcon={resolvedTheme === "dark" ? Sun : Moon}
      >
        {resolvedTheme === "dark" ? "Light" : "Dark"}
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
              color: "var(--om-text-secondary)",
              padding: "0 0.5rem",
              marginBottom: "0.25rem",
            }}
          >
            {group.group}
          </div>
          <div style={{ display: "flex", flexDirection: "column", gap: "0.125rem" }}>
            {group.items.map(([path, title, icon]) => {
              const active = location.pathname === path
              return (
                <NavLink
                  key={path}
                  to={path}
                  onClick={close}
                  className={`nav-link-btn ${active ? "is-active" : ""}`}
                >
                  <span className="nav-link-content">
                    {icon}
                    {title}
                  </span>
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
  const navigate = useNavigate()
  const [projects, setProjects] = useState<Project[]>([])
  const [pid, setPid] = useState(localStorage.getItem("migrator-project") || "")
  const [runs, setRuns] = useState<Run[]>([])
  const [rules, setRules] = useState<Data[]>([])
  const [message, setMessage] = useState("")
  const [ready, setReady] = useState(false)
  const [newOpen, setNewOpen] = useState(false)
  const [mobile, setMobile] = useState(false)
  const [remove, setRemove] = useState(false)
  const [resetConfig, setResetConfig] = useState(false)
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

  const hasActiveRun = runs.some((r) => r.state === "queued" || r.state === "running")

  useEffect(() => {
    if (!ready) return
    void refresh().catch(error)
    const timer = setInterval(() => void refresh().catch(error), hasActiveRun ? 1000 : 15000)
    return () => clearInterval(timer)
  }, [ready, refresh, error, hasActiveRun])

  useEffect(() => {
    localStorage.setItem("migrator-project", pid)
    setRuns([])
  }, [pid])

  useEffect(() => {
    const currentTheme = resolvedTheme === "dark" ? "g100" : "g10"
    document.documentElement.setAttribute("data-theme-mode", currentTheme)
  }, [resolvedTheme])

  const project = projects.find((p) => p.id === pid)

  async function handleProjectCreated(created: Project) {
    setProjects((prev) => [created, ...prev.filter((x) => x.id !== created.id)])
    setPid(created.id)
    setNewOpen(false)
    navigate("/scan")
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

  async function cancel(rid: string) {
    try {
      await api(`/runs/${rid}`, undefined, "DELETE")
      await refresh()
    } catch (e) {
      error(e)
    }
  }

  const active = runs.find((r) => ["running", "queued"].includes(r.state))
  const themeMode = resolvedTheme === "dark" ? "g100" : "g10"

  const addProjectDialog = (
    <ComposedModal
      open={newOpen}
      onClose={() => setNewOpen(false)}
      className="project-modal"
      size="md"
    >
      <ModalHeader
        title="New upgrade workspace"
        label="Project or single module"
        buttonOnClick={() => setNewOpen(false)}
      />
      <ModalBody>
        <OnboardingWizard
          compact
          onCreated={(p) => void handleProjectCreated(p)}
          onCancel={() => setNewOpen(false)}
        />
      </ModalBody>
    </ComposedModal>
  )

  if (!ready) {
    return (
      <Theme theme={themeMode}>
        <div style={{ minHeight: "100vh", display: "flex", alignItems: "center", justifyContent: "center" }}>
          <Empty title="Connecting to local engine">Starting your local workspace…</Empty>
        </div>
      </Theme>
    )
  }

  if (!project) {
    return (
      <Theme theme={themeMode}>
        <div className="onboarding-page">
          <div className="onboarding-theme">
            <ThemeToggle />
          </div>
          <div className="onboarding-layout">
            <section className="onboarding-intro">
              <div className="onboarding-brand">
                <BrandMark size={32} />
                <span className="onboarding-brand-name">Odoo Migrator</span>
              </div>
              <h1>Upgrade a project or single module</h1>
              <p>
                Point to a custom addons folder or a single Odoo module, choose your target version, and run the 3-step upgrade flow: Scan, Preview & Fix, Reports.
              </p>
              {projects.length > 0 && (
                <div style={{ marginTop: "1.5rem" }}>
                  <div className="settings-eyebrow" style={{ marginBottom: "0.5rem" }}>
                    Saved workspaces
                  </div>
                  <div className="onboarding-project-list" role="list" aria-label="Saved projects">
                    {projects.map((p) => (
                      <button
                        key={p.id}
                        type="button"
                        className="onboarding-project-btn"
                        onClick={() => setPid(p.id)}
                      >
                        <strong>{p.name}</strong>
                        <span title={p.root}>{p.root}</span>
                      </button>
                    ))}
                  </div>
                </div>
              )}
            </section>
            <section className="onboarding-card">
              <h2>New workspace</h2>
              {message && <div className="onboarding-error">{message}</div>}
              <OnboardingWizard onCreated={(p) => void handleProjectCreated(p)} />
            </section>
          </div>
        </div>
      </Theme>
    )
  }

  return (
    <Theme theme={themeMode}>
      <div className="app-shell">
        <aside className="app-sidebar">
          <div style={{ display: "flex", flexDirection: "column", gap: "1.25rem", flex: 1, minHeight: 0, overflowY: "auto" }}>
            <div style={{ display: "flex", alignItems: "center", gap: "0.625rem", padding: "0 0.25rem", flexShrink: 0 }}>
              <BrandMark size={28} />
              <h4 style={{ margin: 0, fontSize: "0.875rem", fontWeight: 600 }}>Odoo Migrator</h4>
            </div>

            <Navigation />
          </div>

          <div style={{ paddingTop: "0.75rem", paddingBottom: "0.625rem", borderTop: "1px solid var(--om-border-subtle-01)", display: "flex", justifyContent: "space-between", alignItems: "center", flexShrink: 0 }}>
            <div style={{ display: "flex", alignItems: "center", gap: "0.375rem" }}>
              <span
                style={{
                  width: "8px",
                  height: "8px",
                  borderRadius: "50%",
                  backgroundColor: active
                    ? "var(--om-support-warning)"
                    : ready
                    ? "var(--om-support-success)"
                    : "var(--om-border-subtle-01)",
                }}
              />
              <span style={{ fontSize: "0.75rem", color: "var(--om-text-secondary)", fontFamily: "var(--app-font-mono)" }}>
                {active ? `Running ${active.command}` : "Engine ready"}
              </span>
            </div>
            <Tag type="cool-gray" size="sm" style={{ margin: 0 }}>
              Local
            </Tag>
          </div>
          <div
            style={{
              padding: "0.625rem 0.25rem 0.25rem",
              fontSize: "0.75rem",
              fontWeight: 500,
              color: "var(--om-text-primary)",
              borderTop: "1px solid var(--om-border-subtle-01)",
            }}
          >
            Developed by Mahmoud Walid <span style={{ color: "#ef4444" }} aria-hidden="true">♥</span>
          </div>
        </aside>

        <div className="app-main">
          <header className="app-header">
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: "0.75rem" }}>
              <div style={{ display: "flex", alignItems: "center", gap: "0.75rem", flex: 1, minWidth: 0 }}>
                <Button className="mobile-menu-btn" kind="ghost" size="sm" onClick={() => setMobile(true)}>
                  Menu
                </Button>

                <div style={{ display: "flex", alignItems: "center", gap: "0.5rem", maxWidth: "22rem", flex: 1 }}>
                  <div style={{ flex: 1, minWidth: 0 }}>
                    <SelectField
                      id="top-bar-project-select"
                      label="Current project"
                      hideLabel
                      size="sm"
                      value={pid}
                      onChange={setPid}
                      options={projects.map((p) => [p.id, p.name] as [string, string])}
                      placeholder="Select project"
                    />
                  </div>

                  <Button size="sm" kind="ghost" onClick={() => setNewOpen(true)} style={{ flexShrink: 0 }}>
                    + New
                  </Button>
                </div>
              </div>

              <div style={{ display: "flex", alignItems: "center", gap: "0.75rem" }}>
                {project.migration?.from_version && project.migration?.to_version && (
                  <Tag type="cool-gray" size="sm" style={{ margin: 0, fontFamily: "var(--app-font-mono)" }}>
                    v{project.migration.from_version} → v{project.migration.to_version}
                  </Tag>
                )}
                {active && (
                  <>
                    <Status value={runOutcome(active).label} />
                    <Button size="sm" kind="ghost" onClick={() => void cancel(active.id)}>
                      Stop
                    </Button>
                  </>
                )}
                <ThemeToggle />
              </div>
            </div>
          </header>

          <main className="app-content">
            <div style={{ display: "flex", flexDirection: "column", gap: "1rem" }}>
              {message && (
                <div
                  style={{
                    padding: "0.75rem",
                    backgroundColor: "var(--om-layer-accent-01)",
                    borderLeft: "3px solid var(--om-support-error)",
                    borderRadius: "4px",
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "center",
                  }}
                >
                  <div>
                    <div style={{ fontSize: "0.8125rem", fontWeight: 600, color: "var(--om-support-error)" }}>
                      Action could not complete
                    </div>
                    <div style={{ fontSize: "0.8125rem", color: "var(--om-text-primary)" }}>{message}</div>
                  </div>
                  <Button size="sm" kind="ghost" onClick={() => setMessage("")}>
                    Dismiss
                  </Button>
                </div>
              )}

              <Context.Provider value={{ project, projects, runs, rules, refresh, error, start, cancel }}>
                <PipelineBar />
                <Routes>
                  <Route path="/" element={<Navigate to="/scan" replace />} />
                  <Route path="/scan" element={<Operation command="scan" />} />
                  <Route path="/fixes" element={<Operation command="fix" />} />
                  <Route path="/reports" element={<Reports />} />
                  <Route path="/settings" element={<Settings onRemove={() => setRemove(true)} />} />
                  {/* Backward-compatible redirects */}
                  <Route path="/validation" element={<Navigate to="/scan" replace />} />
                  <Route path="/workflow" element={<Navigate to="/scan" replace />} />
                  <Route path="/baselines" element={<Navigate to="/reports?tab=baselines" replace />} />
                  <Route path="/runs" element={<Navigate to="/reports" replace />} />
                  <Route path="/environment" element={<Navigate to="/settings?tab=diagnostics" replace />} />
                  <Route
                    path="*"
                    element={
                      <Empty title="Page not found">
                        Return to <Link to="/scan">Scan</Link>
                      </Empty>
                    }
                  />
                </Routes>
              </Context.Provider>
            </div>
          </main>
        </div>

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

        <Modal
          open={remove}
          onRequestClose={() => {
            setRemove(false)
            setResetConfig(false)
          }}
          modalHeading="Remove workspace?"
          primaryButtonText={resetConfig ? "Remove & reset configuration" : "Remove workspace"}
          secondaryButtonText="Cancel"
          danger
          onRequestSubmit={() =>
            void api("/projects/" + pid + (resetConfig ? "?reset_config=true" : ""), undefined, "DELETE")
              .then(async () => {
                setRemove(false)
                setResetConfig(false)
                setPid("")
                await refresh()
              })
              .catch(error)
          }
          size="sm"
        >
          <div style={{ display: "flex", flexDirection: "column", gap: "0.75rem" }}>
            <span style={{ fontSize: "0.8125rem", color: "var(--om-text-secondary)" }}>
              Removing only forgets this workspace. Your source files remain untouched on disk.
            </span>
            <Checkbox
              id="reset-project-config"
              labelText="Also delete project configuration file"
              checked={resetConfig}
              onChange={(event) => setResetConfig(event.target.checked)}
            />
            {resetConfig && (
              <div style={{ padding: "0.75rem", backgroundColor: "var(--om-layer-accent-01)", borderLeft: "3px solid var(--om-support-warning)", fontSize: "0.75rem", lineHeight: 1.45 }}>
                <code>{project.config_path}</code> will be deleted from disk.
              </div>
            )}
          </div>
        </Modal>
      </div>
    </Theme>
  )
}
