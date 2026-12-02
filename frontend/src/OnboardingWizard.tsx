import { useEffect, useState } from "react"
import { Button, Tag } from "./ds"
import { api, type Data, type Project } from "./api"
import { PathField, SelectField, TextField } from "./ui"

type FolderInspection = {
  valid: boolean
  error?: string
  path?: string
  suggested_name?: string
  mode: "module" | "project" | "empty"
  modules: string[]
  count: number
  suggested_addons_path?: string
  existing_config?: {
    config_path: string
    from_version: number
    to_version: number
    community_path: string | null
    enterprise_path: string | null
    edition?: string
    addons_paths: string[]
  } | null
}

type SavedOdooRef = { community_path?: string; enterprise_path?: string }

function loadSavedRef(toVersion: string): SavedOdooRef {
  if (!toVersion) return {}
  try {
    const raw = localStorage.getItem(`migrator-odoo-ref:${toVersion}`)
    return raw ? JSON.parse(raw) : {}
  } catch {
    return {}
  }
}

function persistSavedRef(toVersion: string, community: string, enterprise: string) {
  if (!toVersion || !community) return
  try {
    localStorage.setItem(
      `migrator-odoo-ref:${toVersion}`,
      JSON.stringify({ community_path: community, enterprise_path: enterprise || "" }),
    )
  } catch {}
}

const sourceVersionOptions: [string, string][] = [
  ["14", "Odoo 14"],
  ["15", "Odoo 15"],
  ["16", "Odoo 16"],
  ["17", "Odoo 17"],
  ["18", "Odoo 18"],
]

const targetVersionOptions: [string, string][] = [
  ["17", "Odoo 17"],
  ["18", "Odoo 18"],
  ["19", "Odoo 19"],
]

const editionOptions: [string, string][] = [
  ["community", "Community (built-in index ready)"],
  ["enterprise", "Enterprise (local source trees)"],
]

export function OnboardingWizard({
  onCreated,
  onCancel,
  compact = false,
}: {
  onCreated: (project: Project) => void
  onCancel?: () => void
  compact?: boolean
}) {
  const [root, setRoot] = useState("")
  const [name, setName] = useState("")
  const [nameTouched, setNameTouched] = useState(false)
  const [fromVersion, setFromVersion] = useState("16")
  const [toVersion, setToVersion] = useState("19")
  const [edition, setEdition] = useState(() => (loadSavedRef("19").enterprise_path ? "enterprise" : "community"))
  const [communityPath, setCommunityPath] = useState(() => loadSavedRef("19").community_path || "")
  const [enterprisePath, setEnterprisePath] = useState(() => loadSavedRef("19").enterprise_path || "")
  const [inspection, setInspection] = useState<FolderInspection | null>(null)
  const [inspecting, setInspecting] = useState(false)
  const [saving, setSaving] = useState(false)
  const [formError, setFormError] = useState("")

  // Load remembered Odoo Community/Enterprise paths when target version changes
  useEffect(() => {
    const saved = loadSavedRef(toVersion)
    if (saved.community_path && !communityPath) setCommunityPath(saved.community_path)
    if (saved.enterprise_path && !enterprisePath) setEnterprisePath(saved.enterprise_path)
  }, [toVersion])

  // Inspect selected folder automatically to detect Single Module vs Project
  useEffect(() => {
    const clean = root.trim()
    if (!clean) {
      setInspection(null)
      return
    }
    let live = true
    const timer = window.setTimeout(() => {
      setInspecting(true)
      void api<FolderInspection>(`/inspect-folder?path=${encodeURIComponent(clean)}`)
        .then((res) => {
          if (!live) return
          setInspection(res)
          if (res.valid && res.suggested_name && !nameTouched) {
            setName(res.suggested_name)
          }
          if (res.existing_config) {
            const c = res.existing_config
            if (c.from_version) setFromVersion(String(c.from_version))
            if (c.to_version) setToVersion(String(c.to_version))
            if (c.community_path) setCommunityPath(c.community_path)
            if (c.enterprise_path) setEnterprisePath(c.enterprise_path)
            if (c.edition && (c.edition === "community" || c.edition === "enterprise")) {
              setEdition(c.edition)
            } else if (c.enterprise_path) {
              setEdition("enterprise")
            }
          }
        })
        .catch(() => {
          if (live) setInspection(null)
        })
        .finally(() => {
          if (live) setInspecting(false)
        })
    }, 220)
    return () => {
      live = false
      window.clearTimeout(timer)
    }
  }, [root, nameTouched])

  const validVersions = Number(toVersion) > Number(fromVersion)
  const upstreamOk = edition === "community" || Boolean(communityPath.trim())
  const canSubmit = Boolean(
    root.trim() &&
      name.trim() &&
      validVersions &&
      upstreamOk &&
      (!inspection || inspection.valid) &&
      !saving,
  )

  async function handleSubmit() {
    setSaving(true)
    setFormError("")
    try {
      const configPath = inspection?.existing_config?.config_path || ".odoo-migrator/odoo-migrator.toml"
      const created = await api<Project>("/projects", {
        name: name.trim(),
        root: root.trim(),
        config_path: configPath,
      })

      // Fetch current default/existing settings template so we preserve any extra fields
      const currentSettings = await api<Data>(`/projects/${created.id}/settings`)
      const baseCfg = currentSettings.config || {}
      const addonsPath =
        inspection?.existing_config?.addons_paths?.length
          ? inspection.existing_config.addons_paths
          : [inspection?.suggested_addons_path || root.trim()]

      const nextCfg = {
        ...baseCfg,
        project: { ...(baseCfg.project || {}), addons_paths: addonsPath },
        migration: {
          ...(baseCfg.migration || {}),
          from_version: Number(fromVersion),
          to_version: Number(toVersion),
        },
        target: {
          ...(baseCfg.target || {}),
          edition,
          community_path: communityPath.trim(),
          enterprise_path: edition === "community" ? null : (enterprisePath.trim() || null),
        },
      }

      await api(
        `/projects/${created.id}/settings`,
        { config: nextCfg, expected_text: currentSettings.text },
        "PUT",
      )

      persistSavedRef(toVersion, communityPath.trim(), enterprisePath.trim())
      onCreated(created)
    } catch (e) {
      setFormError(e instanceof Error ? e.message : String(e))
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className={`wizard-form ${compact ? "wizard-form--compact" : ""}`}>
      <PathField
        label="Project or module folder *"
        value={root}
        onChange={(val) => {
          setRoot(val)
          if (!nameTouched && val) {
            const clean = val.replace(/[/\\]+$/, "")
            const parts = clean.split(/[/\\]/)
            setName(parts[parts.length - 1] || "")
          }
        }}
      />

      {/* Instant auto-detection feedback */}
      {inspecting && (
        <div className="wizard-detect-row">
          <Tag type="cool-gray" size="sm">Inspecting folder…</Tag>
        </div>
      )}
      {!inspecting && inspection && (
        <div className="wizard-detect-row">
          {!inspection.valid ? (
            <Tag type="red" size="sm">{inspection.error || "Invalid folder"}</Tag>
          ) : inspection.mode === "module" ? (
            <Tag type="green" size="sm">
              Single module · {inspection.modules[0] || inspection.suggested_name}
            </Tag>
          ) : inspection.mode === "project" ? (
            <Tag type="green" size="sm">
              Project · {inspection.count} {inspection.count === 1 ? "module" : "modules"} detected
            </Tag>
          ) : (
            <Tag type="warm-gray" size="sm">
              No Odoo modules found directly in this folder
            </Tag>
          )}
          {inspection.existing_config && (
            <Tag type="blue" size="sm">Existing config loaded</Tag>
          )}
        </div>
      )}

      <div className="wizard-grid">
        <TextField
          label="Workspace name *"
          value={name}
          onChange={(v) => {
            setNameTouched(true)
            setName(v)
          }}
        />
        <div className="wizard-versions">
          <SelectField
            label="From *"
            value={fromVersion}
            onChange={(nextFrom) => {
              setFromVersion(nextFrom)
              if (Number(toVersion) <= Number(nextFrom)) {
                const nextTo = String(Math.min(19, Math.max(17, Number(nextFrom) + 1)))
                setToVersion(nextTo)
                const saved = loadSavedRef(nextTo)
                if (saved.community_path) setCommunityPath(saved.community_path)
                if (saved.enterprise_path !== undefined) setEnterprisePath(saved.enterprise_path || "")
              }
            }}
            options={sourceVersionOptions}
          />
          <SelectField
            label="To *"
            value={toVersion}
            onChange={(v) => {
              setToVersion(v)
              const saved = loadSavedRef(v)
              if (saved.community_path) setCommunityPath(saved.community_path)
              if (saved.enterprise_path !== undefined) setEnterprisePath(saved.enterprise_path || "")
            }}
            options={targetVersionOptions.filter(([v]) => Number(v) > Number(fromVersion))}
          />
        </div>
      </div>

      <SelectField
        label="Target Odoo edition *"
        value={edition}
        onChange={setEdition}
        options={editionOptions}
      />

      <PathField
        label={
          edition === "community"
            ? `Odoo ${toVersion} Community source (optional — uses built-in index if blank)`
            : `Odoo ${toVersion} Community source *`
        }
        value={communityPath}
        onChange={setCommunityPath}
      />

      {edition !== "community" && (
        <PathField
          label={`Odoo ${toVersion} Enterprise source (optional)`}
          value={enterprisePath}
          onChange={setEnterprisePath}
        />
      )}

      {!validVersions && (
        <div className="project-modal-error">Target version must be newer than source version.</div>
      )}
      {formError && <div className="project-modal-error">{formError}</div>}

      <div className="wizard-actions">
        {onCancel && (
          <Button kind="secondary" size="md" onClick={onCancel}>
            Cancel
          </Button>
        )}
        <Button kind="primary" size="md" disabled={!canSubmit} onClick={() => void handleSubmit()}>
          {saving ? "Setting up…" : "Start upgrade →"}
        </Button>
      </div>
    </div>
  )
}
