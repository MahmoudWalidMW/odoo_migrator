import { useEffect, useState, type ReactNode } from "react"
import { Button, Tag } from "@carbon/react"
import { Checkmark, FolderOpen, Information, Save, SettingsAdjust, WarningAlt } from "@carbon/icons-react"
import { api, type Data, lines } from "./api"
import { useApp } from "./context"
import { PageHeader, Panel, PathField, TextField } from "./ui"
import { Toggle } from "./Operations"

type SettingsProps = { embedded?: boolean; onRemove?: () => void }

function SettingsSection({ id, index, title, description, children }: { id: string; index: string; title: string; description: string; children: ReactNode }) {
  return <section id={id} className="settings-section"><div className="settings-section-heading"><span className="settings-section-index">{index}</span><div><h2>{title}</h2><p>{description}</p></div></div><div className="settings-section-body">{children}</div></section>
}

export function Settings({ embedded = false, onRemove }: SettingsProps) {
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

  if (!data) return <div className="settings-page">{!embedded && <PageHeader title="Project settings" subtitle="Control the migration context, source roots, analysis scope, and output artifacts." />}<Panel title="Loading settings" compact><span className="settings-muted">Reading the project configuration…</span></Panel></div>

  const settings = data
  const cfg = settings.config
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
      setData(await api(`/projects/${project.id}/settings`, { config: cfg, expected_text: expected }, "PUT"))
      setSaved(true)
      await refresh()
    } catch (e) { error(e) } finally { setBusy(false) }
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
        <SettingsSection id="identity" index="01" title="Project identity" description="Name the workspace and point it at the local project root."><div className="settings-grid settings-grid--two"><TextField label="Project name" value={name} onChange={setName} /><TextField label="Project folder" value={root} onChange={setRoot} /></div><TextField label="Configuration file" value={configPath} onChange={setConfigPath} help="Path relative to the project folder." /><div className="settings-technical"><FolderOpen size={16} /><span>Resolved configuration: <code title={data.path}>{data.path}</code></span></div></SettingsSection>
        <SettingsSection id="addons" index="02" title="Addon sources" description="Tell the analyzer which custom addon directories belong to this project."><PathField pid={project.id} label="Add a directory" value="" onChange={(v) => update("project", "addons_paths", [...cfg.project.addons_paths.filter((x: string) => x !== v), v])} help="Use Browse to select a folder, then review the list below." /><TextField label="Configured addon paths" value={cfg.project.addons_paths.join("\n")} onChange={(v) => update("project", "addons_paths", lines(v))} multiline help="One local path per line. Relative paths resolve against the project folder." /></SettingsSection>
        <SettingsSection id="migration" index="03" title="Migration target" description="Define the source and target Odoo versions used by rules and reports."><div className="settings-grid settings-grid--two"><TextField label="Source Odoo version" type="number" value={String(cfg.migration.from_version)} onChange={(v) => update("migration", "from_version", Number(v))} /><TextField label="Target Odoo version" type="number" value={String(cfg.migration.to_version)} onChange={(v) => update("migration", "to_version", Number(v))} /></div><div className="settings-callout settings-callout--info"><Information size={18} /><span>Changing these values changes the active rule pack and invalidates previous workflow progress.</span></div></SettingsSection>
        <SettingsSection id="upstream" index="04" title="Odoo references" description="Connect the local Community and optional Enterprise source trees for target indexing."><div className="settings-stack"><PathField pid={project.id} label="Community source" value={cfg.target.community_path || ""} onChange={(v) => update("target", "community_path", v)} help="Required for target symbol indexing." /><PathField pid={project.id} label="Enterprise source (optional)" value={cfg.target.enterprise_path || ""} onChange={(v) => update("target", "enterprise_path", v || null)} help="Only needed when enterprise modules are in scope." /></div></SettingsSection>
        <SettingsSection id="analysis" index="05" title="Analysis scope" description="Choose which code categories the scan should include."><div className="settings-toggle-grid">{Object.keys(cfg.scan).map((key) => <div className="settings-toggle" key={key}><Toggle label={key.replaceAll("_", " ")} value={cfg.scan[key]} onChange={(v) => update("scan", key, v)} /><span>{cfg.scan[key] ? "Included in scans" : "Excluded from scans"}</span></div>)}</div></SettingsSection>
        <SettingsSection id="output" index="06" title="Output artifacts" description="Choose where generated JSON reports are written."><PathField pid={project.id} label="JSON report output" value={cfg.output.json_report} onChange={(v) => update("output", "json_report", v)} /></SettingsSection>
        <div className="settings-savebar"><div><strong>{saved ? "Settings saved" : "Ready to save changes?"}</strong><span>{saved ? "The project configuration is up to date." : "Saving resets the guided workflow to Configure."}</span></div>{saved ? <Tag type="green" renderIcon={Checkmark}>Saved</Tag> : <Tag type="warm-gray" renderIcon={WarningAlt}>Review before saving</Tag>}<Button kind="primary" size="md" onClick={() => void save()} disabled={busy} renderIcon={Save}>{busy ? "Saving…" : "Save settings"}</Button></div>
      </div>
    </div>
  </div>
}
