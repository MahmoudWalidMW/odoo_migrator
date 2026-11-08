import { useEffect, useState } from "react"
import { Button, Tag } from "@carbon/react"
import { api, type Data, lines } from "./api"
import { useApp } from "./context"
import { PageHeader, Panel, PathField, TextField } from "./ui"
import { Toggle } from "./Operations"

export function Settings() {
  const { project, error, refresh } = useApp()
  const [data, setData] = useState<Data>()
  const [name, setName] = useState(project.name)
  const [root, setRoot] = useState(project.root)
  const [configPath, setConfigPath] = useState(project.config_path)
  const [saved, setSaved] = useState(false)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    setName(project.name)
    setRoot(project.root)
    setConfigPath(project.config_path)
    void api(`/projects/${project.id}/settings`).then(setData).catch(error)
  }, [project.id])

  if (!data) {
    return (
      <div style={{ display: "flex", flexDirection: "column", gap: "1rem" }}>
        <PageHeader
          title="Project Settings"
          subtitle="Configure target Odoo versions, source paths, and migration rules."
        />
        <Panel title="Project Settings">
          <span style={{ fontSize: "0.875rem", color: "var(--cds-text-secondary)" }}>
            Loading project settings…
          </span>
        </Panel>
      </div>
    )
  }

  const cfg = data.config

  function update(section: string, key: string, value: unknown) {
    setSaved(false)
    setData((d) => ({
      ...d,
      config: {
        ...d!.config,
        [section]: {
          ...d!.config[section],
          [key]: value,
        },
      },
    }))
  }

  async function save() {
    setBusy(true)
    try {
      let expected = data!.text
      if (name !== project.name || root !== project.root || configPath !== project.config_path) {
        await api(`/projects/${project.id}`, { name, root, config_path: configPath }, "PATCH")
        expected = (await api<Data>(`/projects/${project.id}/settings`)).text
      }
      setData(await api(`/projects/${project.id}/settings`, { config: cfg, expected_text: expected }, "PUT"))
      setSaved(true)
      await refresh()
    } catch (e) {
      error(e)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "1rem" }}>
      <PageHeader
        title="Project Settings"
        subtitle="Manage target Odoo version, directory roots, and migration behavior in odoo-migrator.toml."
      />
      <Panel
        title="Project Settings"
        subtitle={`Configuration loaded from ${data.path}`}
        badge={
          <Tag type="cool-gray" size="sm" style={{ margin: 0 }}>
            odoo-migrator.toml
          </Tag>
        }
      >
        <div style={{ display: "flex", flexDirection: "column", gap: "1.25rem" }}>
          {/* Section: Project Identity */}
          <div>
            <div
              style={{
                fontSize: "0.75rem",
                fontWeight: 600,
                color: "var(--cds-text-secondary)",
                marginBottom: "0.5rem",
              }}
            >
              Project identity & local paths
            </div>
            <div
              style={{
                display: "grid",
                gridTemplateColumns: "repeat(auto-fit, minmax(280px, 1fr))",
                gap: "0.75rem",
              }}
            >
              <TextField label="Project name" value={name} onChange={setName} />
              <TextField label="Project folder" value={root} onChange={setRoot} />
            </div>
            <div style={{ marginTop: "0.75rem" }}>
              <TextField
                label="Configuration file within project"
                value={configPath}
                onChange={setConfigPath}
                help="Path relative to the project folder."
              />
            </div>
            <div style={{ fontSize: "0.75rem", color: "var(--cds-text-secondary)", marginTop: "0.5rem", fontFamily: "var(--app-font-mono)" }}>
              Current configuration: {data.path}
            </div>
          </div>

          {/* Section: Addons Paths */}
          <div style={{ paddingTop: "0.75rem", borderTop: "1px solid var(--cds-border-subtle-01)" }}>
            <div
              style={{
                fontSize: "0.75rem",
                fontWeight: 600,
                color: "var(--cds-text-secondary)",
                marginBottom: "0.5rem",
              }}
            >
              Addons directories
            </div>
            <PathField
              pid={project.id}
              label="Addons directory to add"
              value=""
              onChange={(v) =>
                update("project", "addons_paths", [
                  ...cfg.project.addons_paths.filter((x: string) => x !== "./custom_addons"),
                  v,
                ])
              }
            />
            <div style={{ marginTop: "0.75rem" }}>
              <TextField
                label="Addons paths"
                value={cfg.project.addons_paths.join("\n")}
                onChange={(v) => update("project", "addons_paths", lines(v))}
                multiline
                help="One local path per line. Relative paths are resolved against the project root."
              />
            </div>
          </div>

          {/* Section: Migration Targets */}
          <div style={{ paddingTop: "0.75rem", borderTop: "1px solid var(--cds-border-subtle-01)" }}>
            <div
              style={{
                fontSize: "0.75rem",
                fontWeight: 600,
                color: "var(--cds-text-secondary)",
                marginBottom: "0.5rem",
              }}
            >
              Migration target versions
            </div>
            <div
              style={{
                display: "grid",
                gridTemplateColumns: "repeat(auto-fit, minmax(280px, 1fr))",
                gap: "0.75rem",
              }}
            >
              <TextField
                label="Source Odoo version"
                type="number"
                value={String(cfg.migration.from_version)}
                onChange={(v) => update("migration", "from_version", Number(v))}
              />
              <TextField
                label="Target Odoo version"
                type="number"
                value={String(cfg.migration.to_version)}
                onChange={(v) => update("migration", "to_version", Number(v))}
              />
            </div>
          </div>

          {/* Section: Upstream Reference Sources */}
          <div style={{ paddingTop: "0.75rem", borderTop: "1px solid var(--cds-border-subtle-01)" }}>
            <div
              style={{
                fontSize: "0.75rem",
                fontWeight: 600,
                color: "var(--cds-text-secondary)",
                marginBottom: "0.5rem",
              }}
            >
              Upstream Odoo source references
            </div>
            <div style={{ display: "flex", flexDirection: "column", gap: "0.75rem" }}>
              <PathField
                pid={project.id}
                label="Community source"
                value={cfg.target.community_path || ""}
                onChange={(v) => update("target", "community_path", v)}
                help="Local path to target version Odoo Community source code."
              />
              <PathField
                pid={project.id}
                label="Enterprise source (optional)"
                value={cfg.target.enterprise_path || ""}
                onChange={(v) => update("target", "enterprise_path", v || null)}
                help="Local path to target version Odoo Enterprise source code."
              />
            </div>
          </div>

          {/* Section: Analysis & Scan Flags */}
          <div style={{ paddingTop: "0.75rem", borderTop: "1px solid var(--cds-border-subtle-01)" }}>
            <div
              style={{
                fontSize: "0.75rem",
                fontWeight: 600,
                color: "var(--cds-text-secondary)",
                marginBottom: "0.5rem",
              }}
            >
              Active analysis checkers
            </div>
            <div
              style={{
                display: "grid",
                gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))",
                gap: "0.75rem",
              }}
            >
              {Object.keys(cfg.scan).map((key) => (
                <div
                  key={key}
                  style={{
                    padding: "0.625rem",
                    backgroundColor: "var(--cds-layer-accent-01)",
                    border: "1px solid var(--cds-border-subtle-01)",
                  }}
                >
                  <Toggle
                    label={key.replaceAll("_", " ")}
                    value={cfg.scan[key]}
                    onChange={(v) => update("scan", key, v)}
                  />
                </div>
              ))}
            </div>
          </div>

          {/* Section: Output Options */}
          <div style={{ paddingTop: "0.75rem", borderTop: "1px solid var(--cds-border-subtle-01)" }}>
            <div
              style={{
                fontSize: "0.75rem",
                fontWeight: 600,
                color: "var(--cds-text-secondary)",
                marginBottom: "0.5rem",
              }}
            >
              Output & artifacts
            </div>
            <PathField
              pid={project.id}
              label="JSON report output"
              value={cfg.output.json_report}
              onChange={(v) => update("output", "json_report", v)}
            />
          </div>

          {/* Save Action & Notice */}
          <div style={{ paddingTop: "0.5rem" }}>
            <div style={{ fontSize: "0.75rem", color: "var(--cds-text-secondary)", marginBottom: "0.75rem" }}>
              Saving preserves TOML comments and resets workflow progress. Existing reports remain available.
            </div>
            <div style={{ display: "flex", alignItems: "center", gap: "0.75rem" }}>
              <Button
                kind="primary"
                size="md"
                disabled={busy}
                onClick={() => void save()}
              >
                Save settings
              </Button>
              {saved && (
                <Tag type="green" size="sm" style={{ margin: 0 }}>
                  Settings saved
                </Tag>
              )}
            </div>
          </div>
        </div>
      </Panel>
    </div>
  )
}
