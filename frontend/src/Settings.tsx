import { useEffect, useState } from "react"
import { Button, Tag } from "./ds"
import { Checkmark, Save, WarningAlt } from "./icons"
import { api, type Data } from "./api"
import { useApp } from "./context"
import { PageHeader, Panel, PathField, SelectField, TextField } from "./ui"

type SettingsProps = { embedded?: boolean; onRemove?: () => void; onSaved?: () => void }

export function Settings({ embedded = false, onRemove, onSaved }: SettingsProps) {
  const { project, error, refresh } = useApp()
  const [data, setData] = useState<Data>()
  const [name, setName] = useState(project.name)
  const [saved, setSaved] = useState(false)
  const [busy, setBusy] = useState(false)
  const [indexMsg, setIndexMsg] = useState("")
  const [newAddonPath, setNewAddonPath] = useState("")

  useEffect(() => {
    setName(project.name)
    setSaved(false)
    setNewAddonPath("")
    void api(`/projects/${project.id}/settings`).then(setData).catch(error)
  }, [project.id])

  if (!data) {
    return (
      <div className="settings-page settings-page--clean">
        {!embedded && <PageHeader title="Project settings" />}
        <Panel title="Loading settings" compact>
          <span className="settings-muted">Reading configuration…</span>
        </Panel>
      </div>
    )
  }

  const settings = data
  const cfg = settings.config
  const addonPaths: string[] = (cfg.project.addons_paths || []).filter(
    (path: string) => path && path !== "./custom_addons",
  )
  const addonsReady = addonPaths.length > 0
  const migrationReady =
    Number(cfg.migration.from_version) > 0 &&
    Number(cfg.migration.to_version) > Number(cfg.migration.from_version)
  const targetEdition =
    cfg.target.edition === "enterprise" ||
    (cfg.target.edition !== "community" && Boolean(cfg.target.enterprise_path))
      ? "enterprise"
      : "community"
  const isCommunityEdition = targetEdition === "community"
  const upstreamReady = isCommunityEdition || Boolean(cfg.target.community_path)
  const allRequiredReady = addonsReady && migrationReady && upstreamReady

  const sourceVersionOptions: [string, string][] = [
    ["", "Select version"],
    ["14", "Odoo 14"],
    ["15", "Odoo 15"],
    ["16", "Odoo 16"],
    ["17", "Odoo 17"],
    ["18", "Odoo 18"],
  ]

  const targetVersionOptions: [string, string][] = [
    ["", "Select version"],
    ["17", "Odoo 17"],
    ["18", "Odoo 18"],
    ["19", "Odoo 19"],
  ]

  function update(section: string, key: string, value: unknown) {
    setSaved(false)
    setData((d) => ({
      ...d,
      config: { ...d!.config, [section]: { ...d!.config[section], [key]: value } },
    }))
  }

  function setPrimaryAddonPath(val: string) {
    const rest = addonPaths.slice(1)
    const next = val.trim() ? [val.trim(), ...rest.filter((x) => x !== val.trim())] : rest
    update("project", "addons_paths", next)
  }

  function addExtraAddonPath(val: string) {
    const clean = val.trim()
    if (!clean) return
    if (!addonPaths.includes(clean)) {
      update("project", "addons_paths", [...addonPaths, clean])
    }
    setNewAddonPath("")
  }

  function removeAddonPath(path: string) {
    update(
      "project",
      "addons_paths",
      addonPaths.filter((item) => item !== path),
    )
  }

  async function save() {
    if (!allRequiredReady) {
      error(
        new Error(
          "Complete the required fields before saving: custom addons folder, source/target versions, and Community source.",
        ),
      )
      return false
    }
    setBusy(true)
    try {
      let expected = settings.text
      if (name !== project.name) {
        await api(`/projects/${project.id}`, { name }, "PATCH")
        expected = (await api<Data>(`/projects/${project.id}/settings`)).text
      }
      setData(
        await api(
          `/projects/${project.id}/settings`,
          {
            config: { ...cfg, project: { ...cfg.project, addons_paths: addonPaths } },
            expected_text: expected,
          },
          "PUT",
        ),
      )
      setSaved(true)
      try {
        if (cfg.migration?.to_version && cfg.target?.community_path) {
          localStorage.setItem(
            `migrator-odoo-ref:${cfg.migration.to_version}`,
            JSON.stringify({
              community_path: cfg.target.community_path,
              enterprise_path: cfg.target.enterprise_path || "",
            }),
          )
        }
      } catch {}
      onSaved?.()
      await refresh()
      return true
    } catch (e) {
      error(e)
      return false
    } finally {
      setBusy(false)
    }
  }

  const configContent = (
    <div style={{ display: "flex", flexDirection: "column", gap: "1rem" }}>
      {/* 1. Target Versions & Addons */}
      <Panel
        title="Migration target & custom addons"
        badge={
          <Tag type={addonsReady && migrationReady ? "green" : "warm-gray"} size="sm" style={{ margin: 0 }}>
            {addonsReady && migrationReady ? "Ready" : "Required"}
          </Tag>
        }
      >
        <div className="settings-grid settings-grid--two">
          <SelectField
            label="Source Odoo version *"
            value={String(cfg.migration.from_version ?? "")}
            onChange={(v) => update("migration", "from_version", v ? Number(v) : null)}
            options={sourceVersionOptions}
          />
          <SelectField
            label="Target Odoo version *"
            value={String(cfg.migration.to_version ?? "")}
            onChange={(v) => update("migration", "to_version", v ? Number(v) : null)}
            options={targetVersionOptions.filter(
              ([v]) => !v || !cfg.migration.from_version || Number(v) > Number(cfg.migration.from_version),
            )}
          />
        </div>

        <PathField
          pid={project.id}
          label="Custom addons folder *"
          value={addonPaths[0] || ""}
          onChange={setPrimaryAddonPath}
        />

        {addonPaths.slice(1).map((path) => (
          <div className="settings-path-item" key={path}>
            <code title={path}>{path}</code>
            <Button kind="ghost" size="sm" onClick={() => removeAddonPath(path)}>
              Remove
            </Button>
          </div>
        ))}

        {addonPaths.length >= 1 && (
          <div className="settings-extra-addon">
            <div style={{ flex: 1, minWidth: 0 }}>
              <PathField
                pid={project.id}
                label="Additional addons folder (optional)"
                value={newAddonPath}
                onChange={(v) => {
                  setNewAddonPath(v)
                  if (v && !addonPaths.includes(v)) {
                    addExtraAddonPath(v)
                  }
                }}
              />
            </div>
            {newAddonPath && (
              <Button
                size="md"
                kind="tertiary"
                onClick={() => addExtraAddonPath(newAddonPath)}
              >
                Add folder
              </Button>
            )}
          </div>
        )}
      </Panel>

      {/* 2. Odoo Target References */}
      <Panel
        title="Odoo target references"
        badge={
          <Tag type={upstreamReady ? "green" : "warm-gray"} size="sm" style={{ margin: 0 }}>
            {isCommunityEdition && !cfg.target.community_path
              ? "Built-in index ready"
              : upstreamReady
                ? "Ready"
                : "Required"}
          </Tag>
        }
      >
        <SelectField
          label="Target Odoo edition"
          value={targetEdition}
          onChange={(v) => update("target", "edition", v || "community")}
          options={[
            ["community", "Community Edition (uses built-in index when Community source is blank)"],
            ["enterprise", "Enterprise Edition (Community + Enterprise source trees)"],
          ]}
        />
        <div className="settings-grid settings-grid--two" style={{ marginTop: "0.75rem" }}>
          <PathField
            pid={project.id}
            label={isCommunityEdition ? "Community source (optional)" : "Community source *"}
            value={cfg.target.community_path || ""}
            onChange={(v) => update("target", "community_path", v)}
          />
          {!isCommunityEdition && (
            <PathField
              pid={project.id}
              label="Enterprise source (optional)"
              value={cfg.target.enterprise_path || ""}
              onChange={(v) => update("target", "enterprise_path", v || null)}
            />
          )}
        </div>
      </Panel>

      {/* 3. Project Identity */}
      <Panel title="Project identity" compact>
        <div className="settings-grid settings-grid--two">
          <TextField
            label="Project name"
            value={name}
            onChange={(v) => {
              setSaved(false)
              setName(v)
            }}
          />
          <TextField
            label="Project folder"
            value={project.root}
            disabled
          />
        </div>
      </Panel>

      {/* Bottom save bar */}
      <div className="settings-savebar">
        <div>
          <strong>{saved ? "Settings saved" : "Configuration"}</strong>
        </div>
        {saved ? (
          <Tag type="green" renderIcon={Checkmark}>
            Saved
          </Tag>
        ) : (
          <Tag
            type={allRequiredReady ? "cool-gray" : "warm-gray"}
            renderIcon={allRequiredReady ? undefined : WarningAlt}
          >
            {allRequiredReady ? "Ready to save" : "Required fields missing"}
          </Tag>
        )}
        <Button
          kind="primary"
          size="md"
          onClick={() => void save()}
          disabled={busy}
          renderIcon={Save}
        >
          {busy ? "Saving…" : "Save settings"}
        </Button>
      </div>
    </div>
  )

  if (embedded) {
    return <div className="settings-page settings-page--clean">{configContent}</div>
  }

  async function rebuildIndex() {
    setIndexMsg("")
    try {
      await api(`/projects/${project.id}/runs`, { command: "index", options: { force: true } })
      setIndexMsg("Index rebuild started in background.")
      window.setTimeout(() => setIndexMsg(""), 3500)
    } catch (e) {
      error(e)
    }
  }

  return (
    <div className="settings-page settings-page--clean">
      <PageHeader
        title="Settings"
        actions={
          <div className="settings-header-actions">
            {onRemove && (
              <Button kind="danger--ghost" size="md" onClick={onRemove}>
                Remove workspace
              </Button>
            )}
            <Button kind="tertiary" size="md" onClick={() => void rebuildIndex()}>
              Rebuild Odoo Index
            </Button>
            <Button
              kind="primary"
              size="md"
              onClick={() => void save()}
              disabled={busy}
              renderIcon={Save}
            >
              {busy ? "Saving…" : "Save settings"}
            </Button>
          </div>
        }
      />

      {indexMsg && (
        <div style={{ fontSize: "0.8125rem", color: "var(--om-support-success, #24a148)", marginBottom: "0.75rem" }}>
          {indexMsg}
        </div>
      )}

      {configContent}
    </div>
  )
}
