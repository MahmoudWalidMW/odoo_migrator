import { useEffect, useState, type ReactNode } from "react"
import { Button, Tag } from "@carbon/react"
import { Checkmark, FolderOpen, Information, Save, SettingsAdjust, WarningAlt } from "@carbon/icons-react"
import { api, type Data } from "./api"
import { useApp } from "./context"
import { PageHeader, Panel, PathField, SelectField, TextField } from "./ui"
import { Toggle } from "./Operations"

type SettingsProps = { embedded?: boolean; onRemove?: () => void }

function SettingsSection({ id, index, title, description, children }: { id: string; index: string; title: string; description: string; children: ReactNode }) {
  return <section id={id} className="settings-section"><div className="settings-section-heading"><span className="settings-section-index">{index}</span><div className="settings-section-heading-copy"><h2>{title}</h2><p>{description}</p></div></div><div className="settings-section-body">{children}</div></section>
}

function SettingsStage({ id, index, title, description, meta, done, active, children }: { id: string; index: string; title: string; description: string; meta: string; done?: boolean; active?: boolean; children: ReactNode }) {
  return <div className="settings-section-row"><a href={`#${id}`} className={`settings-stage ${done ? "is-done" : ""} ${active ? "is-active" : ""}`}><span className="settings-stage-marker">{done ? <Checkmark size={14} /> : index}</span><span><strong>{title}</strong><small>{description}</small><em>{meta}</em></span></a><div className="settings-stage-content">{children}</div></div>
}

function reportFolder(reportPath: string) {
  const normalized = reportPath.replaceAll("\\", "/")
  const slash = normalized.lastIndexOf("/")
  return slash >= 0 ? normalized.slice(0, slash) || "/" : "."
}

function reportFile(folder: string) {
  const clean = folder.replace(/[\\/]+$/, "")
  return `${clean || "/"}/migration-report.json`
}

function readConfirmedSections(projectId: string): Record<string, boolean> {
  try {
    const stored = localStorage.getItem(`migrator-settings-confirmed:${projectId}`)
    return stored ? JSON.parse(stored) : {}
  } catch {
    return {}
  }
}

export function Settings({ embedded = false, onRemove }: SettingsProps) {
  const { project, error, refresh } = useApp()
  const [data, setData] = useState<Data>()
  const [name, setName] = useState(project.name)
  const [root, setRoot] = useState(project.root)
  const [configPath, setConfigPath] = useState(project.config_path)
  const [saved, setSaved] = useState(false)
  const [busy, setBusy] = useState(false)
  const [activeSection, setActiveSection] = useState("identity")
  const [confirmedSections, setConfirmedSections] = useState<Record<string, boolean>>(() => readConfirmedSections(project.id))

  useEffect(() => {
    setName(project.name)
    setRoot(project.root)
    setConfigPath(project.config_path)
    setConfirmedSections(readConfirmedSections(project.id))
    void api(`/projects/${project.id}/settings`).then(setData).catch(error)
  }, [project.id])

  useEffect(() => {
    if (!data) return
    const sections = ["identity", "addons", "migration", "upstream", "analysis", "output"].map((id) => document.getElementById(id)).filter(Boolean) as HTMLElement[]
    const observer = new IntersectionObserver((entries) => {
      const visible = entries.filter((entry) => entry.isIntersecting).sort((a, b) => a.boundingClientRect.top - b.boundingClientRect.top)
      if (visible[0]) setActiveSection(visible[0].target.id)
    }, { rootMargin: "-18% 0px -62% 0px", threshold: 0 })
    sections.forEach((section) => observer.observe(section))
    return () => observer.disconnect()
  }, [data])

  useEffect(() => {
    if (!data) return
    setConfirmedSections((current) => {
      if (Object.keys(current).length) return current
      const config = data.config
      const next = {
        identity: true,
        addons: data.exists && config.project.addons_paths.length > 0,
        migration: data.exists && Number(config.migration.from_version) > 0 && Number(config.migration.to_version) > Number(config.migration.from_version),
        upstream: data.exists && Boolean(config.target.community_path),
        analysis: false,
        output: false,
      }
      localStorage.setItem(`migrator-settings-confirmed:${project.id}`, JSON.stringify(next))
      return next
    })
  }, [data])

  if (!data) return <div className="settings-page">{!embedded && <PageHeader title="Project settings" subtitle="Control the migration context, source roots, analysis scope, and output artifacts." />}<Panel title="Loading settings" compact><span className="settings-muted">Reading the project configuration…</span></Panel></div>

  const settings = data
  const cfg = settings.config
  const addonPaths = cfg.project.addons_paths.filter((path: string) => path !== "./custom_addons")
  const addonsReady = addonPaths.length > 0
  const migrationReady = Number(cfg.migration.from_version) > 0 && Number(cfg.migration.to_version) > Number(cfg.migration.from_version)
  const upstreamReady = Boolean(cfg.target.community_path)
  const setupSteps = [
    { id: "addons", title: "Select your custom addons folder", description: "Required for finding Odoo modules to analyze.", done: confirmedSections.addons && addonsReady },
    { id: "migration", title: "Confirm source and target versions", description: "Required to select the correct migration rules.", done: confirmedSections.migration && migrationReady },
    { id: "upstream", title: "Choose the target Community source", description: "Required for target symbol indexing.", done: confirmedSections.upstream && upstreamReady },
    { id: "analysis", title: "Confirm analysis scope", description: "Required to define what the scan includes.", done: confirmedSections.analysis },
    { id: "output", title: "Confirm report folder", description: "Required to choose where the report is written.", done: confirmedSections.output },
  ]
  const setupDone = setupSteps.filter((step) => step.done).length
  const nextSetupStep = setupSteps.find((step) => !step.done)
  const settingsSections = [
    { id: "identity", title: "Project identity", description: "Review workspace details", meta: "Done", done: true },
    { id: "addons", title: "Addon sources", description: "Choose custom modules", meta: confirmedSections.addons ? "Done" : "Required", done: confirmedSections.addons && addonsReady },
    { id: "migration", title: "Migration target", description: "Set source and target", meta: confirmedSections.migration ? "Done" : "Required", done: confirmedSections.migration && migrationReady },
    { id: "upstream", title: "Odoo references", description: "Choose target source", meta: confirmedSections.upstream ? "Done" : "Required", done: confirmedSections.upstream && upstreamReady },
    { id: "analysis", title: "Analysis scope", description: "Confirm scan filters", meta: confirmedSections.analysis ? "Done" : "Required", done: confirmedSections.analysis },
    { id: "output", title: "Output artifacts", description: "Confirm report folder", meta: confirmedSections.output ? "Done" : "Required", done: confirmedSections.output },
  ]
  const versionOptions: [string, string][] = [["", "Select version"], ["16", "Odoo 16"], ["17", "Odoo 17"], ["18", "Odoo 18"], ["19", "Odoo 19"]]
  function update(section: string, key: string, value: unknown) {
    setSaved(false)
    const confirmationKey = section === "project" ? "addons" : section === "migration" ? "migration" : section === "target" ? "upstream" : section === "scan" ? "analysis" : section === "output" ? "output" : undefined
    if (confirmationKey) setConfirmedSections((current) => {
      const next = { ...current, [confirmationKey]: false }
      localStorage.setItem(`migrator-settings-confirmed:${project.id}`, JSON.stringify(next))
      return next
    })
    setData((d) => ({ ...d, config: { ...d!.config, [section]: { ...d!.config[section], [key]: value } } }))
  }
  function confirmSection(id: string, ready = true) {
    if (!ready) {
      error(new Error("Complete this section before confirming it."))
      return
    }
    setConfirmedSections((current) => {
      const next = { ...current, [id]: true }
      localStorage.setItem(`migrator-settings-confirmed:${project.id}`, JSON.stringify(next))
      return next
    })
    setSaved(false)
  }
  function removeAddonPath(path: string) {
    update("project", "addons_paths", addonPaths.filter((item: string) => item !== path))
  }
  async function save() {
    if (!setupSteps.every((step) => step.done)) {
      error(new Error("Before saving, confirm all five setup steps: addons, migration target, Odoo references, analysis scope, and report folder."))
      return false
    }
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

  return <div className="settings-page">
    {!embedded && <PageHeader title="Project settings" subtitle="Control the migration context, source roots, analysis scope, and output artifacts." actions={<div className="settings-header-actions">{onRemove && <Button kind="danger--ghost" size="md" onClick={onRemove}>Remove project</Button>}<Button kind="primary" size="md" onClick={() => void save()} disabled={busy} renderIcon={Save}>{busy ? "Saving…" : "Save settings"}</Button></div>} />}
    <div className="settings-layout">
      <aside className="settings-index" aria-label="Settings sections">
        <div className="settings-index-title">Configuration</div>
        <div className="settings-file"><SettingsAdjust size={16} /><div><strong>odoo-migrator.toml</strong><span title={data.path}>{data.path}</span></div></div>
        <div className="settings-index-note"><Information size={16} /><span>Changes reset the workflow to Configure. Existing reports remain available.</span></div>
      </aside>
      <div className="settings-form">
        <div className="settings-context-bar"><div><span className="settings-eyebrow">Active project</span><strong>{name}</strong></div><span className="settings-path" title={data.path}>{data.path}</span></div>
        <div className="settings-required-guide"><div><span className="settings-eyebrow">Start here</span><strong>{nextSetupStep ? `Complete: ${nextSetupStep.title}` : "Required setup is complete"}</strong><p>{nextSetupStep ? "Complete the five setup steps in order. Project identity is already available for review." : "Save your settings, then run the first scan from the dashboard."}</p></div><div className="settings-required-progress"><strong>{setupDone}/5</strong><span>required complete</span></div>{nextSetupStep && <a href={`#${nextSetupStep.id}`}>Go to next step <span aria-hidden="true">→</span></a>}</div>
        <div className="settings-sections-stack">
          <SettingsStage id="identity" index="01" title="Project identity" description="Review workspace details" meta={settingsSections[0].meta} done={settingsSections[0].done} active={activeSection === "identity"}><SettingsSection id="identity" index="01" title="Project identity" description="Review the workspace name and local root created when you added the project."><div className="settings-grid settings-grid--two"><TextField label="Project name" value={name} onChange={setName} /><TextField label="Project folder" value={root} onChange={setRoot} /></div><TextField label="Configuration file" value={configPath} onChange={setConfigPath} help="Path relative to the project folder." /><div className="settings-technical"><FolderOpen size={16} /><span>Resolved configuration: <code title={data.path}>{data.path}</code></span></div></SettingsSection></SettingsStage>
          <SettingsStage id="addons" index="02" title="Addon sources" description="Choose custom modules" meta={settingsSections[1].meta} done={settingsSections[1].done} active={activeSection === "addons"}><SettingsSection id="addons" index="02" title="Addon sources" description="Choose the folder that contains the custom Odoo modules you want to migrate."><PathField pid={project.id} label="Add custom addons folder *" value="" onChange={(v) => update("project", "addons_paths", [...addonPaths.filter((x: string) => x !== v), v].filter(Boolean))} help="Browse to a folder containing your custom Odoo modules." /><div className="settings-path-list"><div className="settings-field-caption"><strong>Selected addon folders</strong><span>{addonPaths.length ? `${addonPaths.length} folder${addonPaths.length === 1 ? "" : "s"} selected` : "No folders selected yet"}</span></div>{addonPaths.length ? addonPaths.map((path: string) => <div className="settings-path-item" key={path}><code title={path}>{path}</code><Button kind="ghost" size="sm" onClick={() => removeAddonPath(path)}>Remove</Button></div>) : <div className="settings-path-empty">Choose a folder above. You can add more than one folder if your project uses separate addon roots.</div>}</div><div className="settings-section-confirm"><Button size="sm" kind={confirmedSections.addons ? "tertiary" : "primary"} onClick={() => confirmSection("addons", addonsReady)} disabled={!addonsReady}>{confirmedSections.addons ? "Confirmed" : "Confirm choices"}</Button>{confirmedSections.addons && <Tag type="green" renderIcon={Checkmark}>Done</Tag>}</div></SettingsSection></SettingsStage>
          <SettingsStage id="migration" index="03" title="Migration target" description="Set source and target" meta={settingsSections[2].meta} done={settingsSections[2].done} active={activeSection === "migration"}><SettingsSection id="migration" index="03" title="Migration target" description="Tell the analyzer which Odoo upgrade you are preparing."><div className="settings-grid settings-grid--two"><SelectField label="Source Odoo version *" value={String(cfg.migration.from_version ?? "")} onChange={(v) => update("migration", "from_version", v ? Number(v) : null)} options={versionOptions} /><SelectField label="Target Odoo version *" value={String(cfg.migration.to_version ?? "")} onChange={(v) => update("migration", "to_version", v ? Number(v) : null)} options={versionOptions} /></div><div className="settings-callout settings-callout--info"><Information size={18} /><span>Choose the versions you are migrating from and to. These values select the migration rule pack.</span></div><div className="settings-section-confirm"><Button size="sm" kind={confirmedSections.migration ? "tertiary" : "primary"} onClick={() => confirmSection("migration", migrationReady)} disabled={!migrationReady}>{confirmedSections.migration ? "Confirmed" : "Confirm choices"}</Button>{confirmedSections.migration && <Tag type="green" renderIcon={Checkmark}>Done</Tag>}</div></SettingsSection></SettingsStage>
          <SettingsStage id="upstream" index="04" title="Odoo references" description="Choose target source" meta={settingsSections[3].meta} done={settingsSections[3].done} active={activeSection === "upstream"}><SettingsSection id="upstream" index="04" title="Odoo references" description="Point to the local target source used to understand available models, fields, and methods."><div className="settings-stack"><PathField pid={project.id} label="Community source *" value={cfg.target.community_path || ""} onChange={(v) => update("target", "community_path", v)} help="Required for target symbol indexing and accurate findings." /><PathField pid={project.id} label="Enterprise source" value={cfg.target.enterprise_path || ""} onChange={(v) => update("target", "enterprise_path", v || null)} help="Optional. Add this only when enterprise modules are in your project scope." /></div><div className="settings-section-confirm"><Button size="sm" kind={confirmedSections.upstream ? "tertiary" : "primary"} onClick={() => confirmSection("upstream", upstreamReady)} disabled={!upstreamReady}>{confirmedSections.upstream ? "Confirmed" : "Confirm choices"}</Button>{confirmedSections.upstream && <Tag type="green" renderIcon={Checkmark}>Done</Tag>}</div></SettingsSection></SettingsStage>
          <SettingsStage id="analysis" index="05" title="Analysis scope" description="Optional scan filters" meta={settingsSections[4].meta} done={settingsSections[4].done} active={activeSection === "analysis"}><SettingsSection id="analysis" index="05" title="Analysis scope" description="Optional filters for what the scan includes."><div className="settings-toggle-grid">{Object.keys(cfg.scan).map((key) => <div className="settings-toggle" key={key}><Toggle label={key.replaceAll("_", " ")} value={cfg.scan[key]} onChange={(v) => update("scan", key, v)} /><span>{cfg.scan[key] ? "Included in scans" : "Excluded from scans"}</span></div>)}</div><div className="settings-section-confirm"><Button size="sm" kind={confirmedSections.analysis ? "tertiary" : "primary"} onClick={() => confirmSection("analysis")}>{confirmedSections.analysis ? "Confirmed" : "Confirm choices"}</Button>{confirmedSections.analysis && <Tag type="green" renderIcon={Checkmark}>Done</Tag>}</div></SettingsSection></SettingsStage>
          <SettingsStage id="output" index="06" title="Output artifacts" description="Optional report location" meta={settingsSections[5].meta} done={settingsSections[5].done} active={activeSection === "output"}><SettingsSection id="output" index="06" title="Output artifacts" description="Choose the folder where the generated report will be saved."><PathField pid={project.id} label="Report folder" value={reportFolder(cfg.output.json_report)} onChange={(v) => update("output", "json_report", reportFile(v))} help={`The report will be saved as migration-report.json inside this folder.`} /><div className="settings-technical"><FolderOpen size={16} /><span>Output file: <code>{cfg.output.json_report}</code></span></div><div className="settings-section-confirm"><Button size="sm" kind={confirmedSections.output ? "tertiary" : "primary"} onClick={() => confirmSection("output")}>{confirmedSections.output ? "Confirmed" : "Confirm choices"}</Button>{confirmedSections.output && <Tag type="green" renderIcon={Checkmark}>Done</Tag>}</div></SettingsSection></SettingsStage>
        </div>
        <div className="settings-savebar"><div><strong>{saved ? "Settings saved" : "Ready to save changes?"}</strong><span>{saved ? "The project configuration is up to date." : "Saving resets the guided workflow to Configure."}</span></div>{saved ? <Tag type="green" renderIcon={Checkmark}>Saved</Tag> : <Tag type="warm-gray" renderIcon={WarningAlt}>Review before saving</Tag>}<Button kind="primary" size="md" onClick={() => void save()} disabled={busy} renderIcon={Save}>{busy ? "Saving…" : "Save settings"}</Button></div>
      </div>
    </div>
  </div>
}
