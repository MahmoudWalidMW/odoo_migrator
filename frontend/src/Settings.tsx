import { useEffect, useState, type ReactNode } from "react"
import { Button, Tag } from "@carbon/react"
import { Checkmark, FolderOpen, Information, Save, SettingsAdjust, WarningAlt } from "@carbon/icons-react"
import { api, type Data, lines } from "./api"
import { useApp } from "./context"
import { PageHeader, Panel, PathField, TextField } from "./ui"
import { Toggle } from "./Operations"
import { useNavigate } from "react-router-dom"

type SettingsProps = { embedded?: boolean; onRemove?: () => void }

function SettingsSection({ id, index, title, description, children }: { id: string; index: string; title: string; description: string; children: ReactNode }) {
  return <section id={id} className="settings-section"><div className="settings-section-heading"><span className="settings-section-index">{index}</span><div className="settings-section-heading-copy"><h2>{title}</h2><p>{description}</p></div></div><div className="settings-section-body">{children}</div></section>
}

export function Settings({ embedded = false, onRemove }: SettingsProps) {
  const { project, error, refresh, runs } = useApp()
  const navigate = useNavigate()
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

  if (!data) return <div className="settings-page">{!embedded && <PageHeader title="Project settings" subtitle="Control the migration context, source roots, analysis scope, and output artifacts." />}<Panel title="Loading settings" compact><span className="settings-muted">Reading the project configuration…</span></Panel></div>

  const settings = data
  const cfg = settings.config
  const addonPaths = cfg.project.addons_paths.filter((path: string) => path !== "./custom_addons")
  const setupSteps = [
    { id: "addons", title: "Select your custom addons folder", description: "Required for finding Odoo modules to analyze.", done: addonPaths.length > 0 },
    { id: "migration", title: "Confirm source and target versions", description: "Required to select the correct migration rules.", done: Number(cfg.migration.from_version) > 0 && Number(cfg.migration.to_version) > Number(cfg.migration.from_version) },
    { id: "upstream", title: "Choose the target Community source", description: "Required for target symbol indexing.", done: Boolean(cfg.target.community_path) },
  ]
  const setupDone = setupSteps.filter((step) => step.done).length
  const nextSetupStep = setupSteps.find((step) => !step.done)
  const hasCompletedScan = runs.some((run) => run.command === "scan" && run.state === "completed")
  function update(section: string, key: string, value: unknown) {
    setSaved(false)
    setData((d) => ({ ...d, config: { ...d!.config, [section]: { ...d!.config[section], [key]: value } } }))
  }
  async function save() {
    setBusy(true)
    try {
      let expected = settings.text
      if (name !== project.name || root !== project.root || configPath !== project.config_path) {
        await api(`/projects/${project.id}`, { name, root, config_path: configPath }, "PATCH")
        expected = (await api<Data>(`/projects/${project.id}/settings`)).text
      }
      setData(await api(`/projects/${project.id}/settings`, { config: { ...cfg, project: { ...cfg.project, addons_paths: addonPaths } }, expected_text: expected }, "PUT"))
      setSaved(true)
      await refresh()
      return true
    } catch (e) { error(e); return false } finally { setBusy(false) }
  }
  async function saveAndRunScan() {
    if (await save()) navigate("/scan")
  }

  return <div className="settings-page">
    {!embedded && <PageHeader title="Project settings" subtitle="Control the migration context, source roots, analysis scope, and output artifacts." actions={<div className="settings-header-actions">{onRemove && <Button kind="danger--ghost" size="md" onClick={onRemove}>Remove project</Button>}<Button kind="primary" size="md" onClick={() => void save()} disabled={busy} renderIcon={Save}>{busy ? "Saving…" : "Save settings"}</Button></div>} />}
    <div className="settings-layout">
      <aside className="settings-index" aria-label="Settings sections">
        <div className="settings-index-title">Configuration</div>
        <div className="settings-file"><SettingsAdjust size={16} /><div><strong>odoo-migrator.toml</strong><span title={data.path}>{data.path}</span></div></div>
        <nav>{[["identity", "Project identity"], ["addons", "Addon sources"], ["migration", "Migration target"], ["upstream", "Odoo references"], ["analysis", "Analysis scope"], ["output", "Output artifacts"]].map(([id, label], index) => <a href={`#${id}`} key={id}><span>{String(index + 1).padStart(2, "0")}</span>{label}</a>)}</nav>
        <div className="settings-index-note"><Information size={16} /><span>Changes reset the workflow to Configure. Existing reports remain available.</span></div>
      </aside>
      <div className="settings-form">
        <div className="settings-context-bar"><div><span className="settings-eyebrow">Active project</span><strong>{name}</strong></div><span className="settings-path" title={data.path}>{data.path}</span></div>
        <div className="settings-setup-guide"><div className="settings-setup-header"><div><span className="settings-eyebrow">First-time setup</span><h2>Get this project ready to scan</h2><p>Complete the three required items below in order. The remaining settings are optional and can be adjusted later.</p></div><div className="settings-setup-count"><strong>{setupDone}/3</strong><span>required complete</span></div></div><div className="settings-setup-steps">{setupSteps.map((step, index) => <a href={`#${step.id}`} className={`settings-setup-step ${step.done ? "is-done" : nextSetupStep?.id === step.id ? "is-next" : ""}`} key={step.id}><span className="settings-setup-number">{step.done ? <Checkmark size={16} /> : index + 1}</span><span><strong>{step.title}</strong><small>{step.description}</small></span><span className="settings-setup-state">{step.done ? "Done" : nextSetupStep?.id === step.id ? "Next" : "Later"}</span></a>)}</div><div className={`settings-next-step ${nextSetupStep ? "" : "settings-next-step--ready"}`}>{nextSetupStep ? <><Information size={16} /><span><strong>Next:</strong> {nextSetupStep.title}</span><a href={`#${nextSetupStep.id}`}>Go to it</a></> : <><Checkmark size={16} /><span><strong>Everything required is filled in.</strong> {hasCompletedScan ? "You can run another scan when you are ready." : "Save these settings, then create your first scan."}</span><Button size="sm" kind="primary" onClick={() => void saveAndRunScan()} disabled={busy}>{hasCompletedScan ? "Run another scan" : "Save & run first scan"}</Button></>}</div></div>
        <SettingsSection id="identity" index="01" title="Project identity" description="Review the workspace name and local root created when you added the project."><div className="settings-grid settings-grid--two"><TextField label="Project name" value={name} onChange={setName} /><TextField label="Project folder" value={root} onChange={setRoot} /></div><TextField label="Configuration file" value={configPath} onChange={setConfigPath} help="Path relative to the project folder." /><div className="settings-technical"><FolderOpen size={16} /><span>Resolved configuration: <code title={data.path}>{data.path}</code></span></div></SettingsSection>
        <SettingsSection id="addons" index="02" title="Addon sources" description="Choose the folder that contains the custom Odoo modules you want to migrate."><PathField pid={project.id} label="Custom addons directory *" value="" onChange={(v) => update("project", "addons_paths", [...addonPaths.filter((x: string) => x !== v), v].filter(Boolean))} help="Browse to the directory that contains your addon modules." /><TextField label="Selected addon directories" value={addonPaths.join("\n")} onChange={(v) => update("project", "addons_paths", lines(v))} multiline help="One directory per line." /></SettingsSection>
        <SettingsSection id="migration" index="03" title="Migration target" description="Tell the analyzer which Odoo upgrade you are preparing."><div className="settings-grid settings-grid--two"><TextField label="Source Odoo version *" type="number" value={String(cfg.migration.from_version)} onChange={(v) => update("migration", "from_version", Number(v))} /><TextField label="Target Odoo version *" type="number" value={String(cfg.migration.to_version)} onChange={(v) => update("migration", "to_version", Number(v))} /></div><div className="settings-callout settings-callout--info"><Information size={18} /><span>These values choose the migration rule pack. Set them before running the scan.</span></div></SettingsSection>
        <SettingsSection id="upstream" index="04" title="Odoo references" description="Point to the local target source used to understand available models, fields, and methods."><div className="settings-stack"><PathField pid={project.id} label="Community source *" value={cfg.target.community_path || ""} onChange={(v) => update("target", "community_path", v)} help="Required for target symbol indexing and accurate findings." /><PathField pid={project.id} label="Enterprise source" value={cfg.target.enterprise_path || ""} onChange={(v) => update("target", "enterprise_path", v || null)} help="Optional. Add this only when enterprise modules are in your project scope." /></div></SettingsSection>
        <SettingsSection id="analysis" index="05" title="Analysis scope" description="Optional filters for what the scan includes."><div className="settings-toggle-grid">{Object.keys(cfg.scan).map((key) => <div className="settings-toggle" key={key}><Toggle label={key.replaceAll("_", " ")} value={cfg.scan[key]} onChange={(v) => update("scan", key, v)} /><span>{cfg.scan[key] ? "Included in scans" : "Excluded from scans"}</span></div>)}</div></SettingsSection>
        <SettingsSection id="output" index="06" title="Output artifacts" description="Optional location for generated JSON reports."><PathField pid={project.id} label="JSON report output" value={cfg.output.json_report} onChange={(v) => update("output", "json_report", v)} /></SettingsSection>
        <div className="settings-savebar"><div><strong>{saved ? "Settings saved" : "Ready to save changes?"}</strong><span>{saved ? "The project configuration is up to date." : "Saving resets the guided workflow to Configure."}</span></div>{saved ? <Tag type="green" renderIcon={Checkmark}>Saved</Tag> : <Tag type="warm-gray" renderIcon={WarningAlt}>Review before saving</Tag>}<Button kind="primary" size="md" onClick={() => void save()} disabled={busy} renderIcon={Save}>{busy ? "Saving…" : "Save settings"}</Button></div>
      </div>
    </div>
  </div>
}
