import { useState, type ReactNode } from "react"
import {
  Button,
  InlineNotification,
  Modal,
  Select,
  SelectItem,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableHeader,
  TableRow,
  Tag,
  TextArea,
  TextInput,
  Tile,
} from "@carbon/react"
import { ArrowRight, InformationFilled, WarningFilled, ErrorFilled, CheckmarkFilled } from "@carbon/icons-react"
import { api, type Data } from "./api"

export function PageHeader({
  title,
  subtitle,
  tags,
  actions,
}: {
  title: string
  subtitle?: ReactNode
  tags?: ReactNode
  actions?: ReactNode
}) {
  return (
    <div className="wb-page-header">
      <div className="wb-page-header-main">
        <div className="wb-page-header-title-row">
          <h1 className="wb-page-title">{title}</h1>
          {tags && <div className="wb-page-header-tags">{tags}</div>}
        </div>
        {subtitle && <div className="wb-page-subtitle">{subtitle}</div>}
      </div>
      {actions && <div className="wb-page-header-actions">{actions}</div>}
    </div>
  )
}

export function SectionHeader({
  title,
  description,
  badge,
  actions,
}: {
  title: string
  description?: string
  badge?: ReactNode
  actions?: ReactNode
}) {
  return (
    <div className="wb-section-header">
      <div>
        <div style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
          <h2 className="wb-section-title">{title}</h2>
          {badge}
        </div>
        {description && <p className="wb-section-description">{description}</p>}
      </div>
      {actions && <div style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>{actions}</div>}
    </div>
  )
}

export function ActionBanner({
  kind = "info",
  title,
  description,
  actionText,
  onAction,
  actionLink,
}: {
  kind?: "info" | "warning" | "error" | "success"
  title: string
  description: ReactNode
  actionText?: string
  onAction?: () => void
  actionLink?: ReactNode
}) {
  const icons = {
    info: <InformationFilled size={20} style={{ color: "var(--cds-support-info)" }} />,
    warning: <WarningFilled size={20} style={{ color: "var(--cds-support-warning)" }} />,
    error: <ErrorFilled size={20} style={{ color: "var(--cds-support-error)" }} />,
    success: <CheckmarkFilled size={20} style={{ color: "var(--cds-support-success)" }} />,
  }

  return (
    <div className={`wb-action-banner wb-action-banner--${kind}`}>
      <div style={{ display: "flex", alignItems: "flex-start", gap: "0.75rem", flex: 1, minWidth: 0 }}>
        <div style={{ marginTop: "2px", flexShrink: 0 }}>{icons[kind]}</div>
        <div>
          <div className="wb-action-banner-title">{title}</div>
          <div className="wb-action-banner-desc">{description}</div>
        </div>
      </div>
      {(actionText || actionLink) && (
        <div style={{ flexShrink: 0, display: "flex", alignItems: "center", gap: "0.5rem" }}>
          {actionText && (
            <Button size="sm" kind={kind === "error" ? "danger" : "primary"} onClick={onAction}>
              {actionText}
            </Button>
          )}
          {actionLink}
        </div>
      )}
    </div>
  )
}

export function Panel({
  title,
  subtitle,
  children,
  actions,
  badge,
  compact = false,
}: {
  title?: string
  subtitle?: string
  children: ReactNode
  actions?: ReactNode
  badge?: ReactNode
  compact?: boolean
}) {
  return (
    <section className="panel-card">
      {title && (
        <div
          className="panel-header"
          style={{
            padding: compact ? "0.5rem 0.875rem" : "0.75rem 1rem",
          }}
        >
          <div style={{ display: "flex", alignItems: "center", gap: "0.625rem", minWidth: 0, flexWrap: "wrap" }}>
            <h3
              style={{
                margin: 0,
                fontSize: compact ? "0.875rem" : "1rem",
                fontWeight: 600,
                color: "var(--cds-text-primary)",
                lineHeight: 1.25,
              }}
            >
              {title}
            </h3>
            {badge}
            {subtitle && (
              <span style={{ fontSize: "0.75rem", color: "var(--cds-text-secondary)" }}>
                · {subtitle}
              </span>
            )}
          </div>
          {actions && <div style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>{actions}</div>}
        </div>
      )}
      <div
        className="panel-body"
        style={{
          padding: compact ? "0.75rem 0.875rem" : "1rem",
          display: "flex",
          flexDirection: "column",
          gap: compact ? "0.75rem" : "1rem",
        }}
      >
        {children}
      </div>
    </section>
  )
}

export function StatTile({
  label,
  value,
  status = "neutral",
  subtext,
  onClick,
}: {
  label: string
  value: ReactNode
  status?: "neutral" | "danger" | "warning" | "success" | "info"
  subtext?: string
  onClick?: () => void
}) {
  const dotColor =
    status === "danger"
      ? "var(--cds-support-error)"
      : status === "warning"
      ? "var(--cds-support-warning)"
      : status === "success"
      ? "var(--cds-support-success)"
      : status === "info"
      ? "var(--cds-support-info)"
      : "var(--cds-border-subtle-01)"

  return (
    <div
      className={`stat-tile stat-tile--${status} ${onClick ? "is-clickable" : ""}`}
      onClick={onClick}
      role={onClick ? "button" : undefined}
      tabIndex={onClick ? 0 : undefined}
      onKeyDown={onClick ? (e) => e.key === "Enter" && onClick() : undefined}
    >
      <div className="stat-label">
        <span>{label}</span>
        <span
          style={{
            width: "8px",
            height: "8px",
            borderRadius: "50%",
            backgroundColor: dotColor,
            display: "inline-block",
          }}
        />
      </div>
      <div className="stat-value">{value}</div>
      {subtext && <div className="stat-subtext">{subtext}</div>}
    </div>
  )
}

export function Status({ value }: { value: string }) {
  const normalized = value.toLowerCase()
  const isSuccess = ["completed", "finished", "applied", "passed", "pass", "clean", "ready"].includes(normalized)
  const isDanger = ["failed", "fail", "error", "blocker", "blocked", "interrupted", "finished · blockers found", "execution failed"].includes(normalized)
  const isWarning = ["queued", "running", "manual", "waived", "stale", "warning", "not run"].includes(normalized)

  const tagType = isSuccess
    ? "green"
    : isDanger
    ? "red"
    : isWarning
    ? "warm-gray"
    : "cool-gray"

  const label = value.replaceAll("_", " ")

  return (
    <Tag type={tagType} size="sm" style={{ margin: 0, textTransform: "none" }}>
      {label}
    </Tag>
  )
}

export function Empty({
  title,
  children,
  action,
}: {
  title?: string
  children: ReactNode
  action?: ReactNode
}) {
  return (
    <Tile
      style={{
        padding: "2.5rem 1.5rem",
        textAlign: "center",
        backgroundColor: "var(--cds-layer-01)",
        border: "1px solid var(--cds-border-subtle-01)",
      }}
    >
      <div style={{ maxWidth: "28rem", margin: "0 auto", display: "flex", flexDirection: "column", gap: "0.5rem", alignItems: "center" }}>
        {title && (
          <h4 style={{ margin: 0, fontSize: "1rem", fontWeight: 600, color: "var(--cds-text-primary)" }}>
            {title}
          </h4>
        )}
        <div style={{ fontSize: "0.875rem", color: "var(--cds-text-secondary)", lineHeight: 1.5 }}>{children}</div>
        {action && <div style={{ paddingTop: "0.75rem" }}>{action}</div>}
      </div>
    </Tile>
  )
}

export function TextField({
  label,
  value,
  onChange,
  help,
  multiline = false,
  type = "text",
}: {
  label: string
  value: string
  onChange: (v: string) => void
  help?: string
  multiline?: boolean
  type?: string
}) {
  const id = "field-" + label.toLowerCase().replace(/[^a-z0-9]+/g, "-")

  if (multiline) {
    return (
      <TextArea
        id={id}
        labelText={label}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        helperText={help}
        rows={3}
        style={{ fontFamily: "var(--app-font-mono)", fontSize: "0.8125rem" }}
      />
    )
  }

  return (
    <TextInput
      id={id}
      labelText={label}
      type={type}
      value={value}
      onChange={(e) => onChange(e.target.value)}
      helperText={help}
      size="md"
    />
  )
}

export function SelectField({
  label,
  value,
  onChange,
  options,
}: {
  label: string
  value: string
  onChange: (v: string) => void
  options: [string, string][]
}) {
  const id = "select-" + label.toLowerCase().replace(/[^a-z0-9]+/g, "-")

  return (
    <Select
      id={id}
      labelText={label}
      value={value}
      onChange={(e) => onChange(e.target.value)}
      size="md"
    >
      {options.map(([v, l]) => (
        <SelectItem key={v} value={v} text={l} />
      ))}
    </Select>
  )
}

export function DataTable({
  rows,
  columns,
}: {
  rows: Data[]
  columns: [string, string][]
}) {
  return (
    <TableContainer style={{ padding: 0 }}>
      <Table size="sm" useZebraStyles>
        <TableHead>
          <TableRow>
            {columns.map(([key, label]) => (
              <TableHeader key={key} style={{ fontSize: "0.75rem", textTransform: "none" }}>
                {label}
              </TableHeader>
            ))}
          </TableRow>
        </TableHead>
        <TableBody>
          {rows.map((row, index) => (
            <TableRow key={index}>
              {columns.map(([key]) => (
                <TableCell key={key} style={{ fontSize: "0.8125rem", whiteSpace: "pre-wrap" }}>
                  {typeof row[key] === "object" ? JSON.stringify(row[key]) : String(row[key] ?? "—")}
                </TableCell>
              ))}
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </TableContainer>
  )
}

export function PathField({
  pid,
  label,
  value,
  onChange,
  help,
}: {
  pid?: string
  label: string
  value: string
  onChange: (v: string) => void
  help?: string
}) {
  const [open, setOpen] = useState(false)
  const [folder, setFolder] = useState<Data>()
  const [error, setError] = useState("")
  const inputId = "path-" + label.toLowerCase().replace(/[^a-z0-9]+/g, "-")

  async function handleBrowse() {
    try {
      const res = await api<{ path: string | null }>("/pick-folder")
      if (res && res.path) {
        onChange(res.path)
        return
      }
    } catch {}
    setOpen(true)
    void browse(value)
  }

  async function browse(path: string) {
    try {
      const url = pid
        ? `/projects/${pid}/browse?path=${encodeURIComponent(path)}`
        : `/browse?path=${encodeURIComponent(path)}`
      setFolder(await api(url))
      setError("")
    } catch (e) {
      setError(String(e))
    }
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "0.25rem" }}>
      <label
        htmlFor={inputId}
        style={{
          fontSize: "0.75rem",
          fontWeight: 500,
          color: "var(--cds-text-secondary)",
        }}
      >
        {label}
      </label>
      <div style={{ display: "flex", gap: "0.5rem", alignItems: "flex-start" }}>
        <input
          id={inputId}
          aria-label={label}
          type="text"
          value={value}
          onChange={(e) => onChange(e.target.value)}
          className="cds--text-input cds--text-input--md"
          style={{ flex: 1, backgroundColor: "var(--cds-field-01)" }}
        />
        <Button
          size="md"
          kind="tertiary"
          onClick={() => void handleBrowse()}
          style={{ flexShrink: 0 }}
        >
          Browse…
        </Button>
      </div>
      {help && (
        <span style={{ fontSize: "0.75rem", color: "var(--cds-text-secondary)", marginTop: "0.125rem" }}>
          {help}
        </span>
      )}

      <Modal
        open={open}
        onRequestClose={() => setOpen(false)}
        modalHeading="Browse local file system"
        primaryButtonText="Select this folder"
        secondaryButtonText="Cancel"
        primaryButtonDisabled={!folder}
        onRequestSubmit={() => {
          if (folder?.path) {
            onChange(folder.path)
            setOpen(false)
          }
        }}
        size="md"
      >
        <div style={{ display: "flex", flexDirection: "column", gap: "0.75rem" }}>
          {error && (
            <div style={{ fontSize: "0.8125rem", color: "var(--cds-support-error)" }}>
              {error}
            </div>
          )}
          <div
            style={{
              padding: "0.5rem 0.75rem",
              backgroundColor: "var(--cds-layer-accent-01)",
              border: "1px solid var(--cds-border-subtle-01)",
              fontFamily: "var(--app-font-mono)",
              fontSize: "0.8125rem",
              wordBreak: "break-all",
            }}
          >
            {folder?.path || "—"}
          </div>
          <div style={{ display: "flex", justifyContent: "space-between", gap: "0.5rem" }}>
            <Button
              size="sm"
              kind="ghost"
              disabled={!folder?.parent}
              onClick={() => void browse(folder?.parent)}
            >
              ↑ Parent folder
            </Button>
          </div>
          <div
            style={{
              maxHeight: "18rem",
              overflowY: "auto",
              border: "1px solid var(--cds-border-subtle-01)",
              backgroundColor: "var(--cds-layer-01)",
              padding: "0.25rem",
              display: "flex",
              flexDirection: "column",
              gap: "0.125rem",
            }}
          >
            {folder?.entries?.map((entry: Data) => (
              <button
                key={entry.path}
                type="button"
                style={{
                  display: "flex",
                  alignItems: "center",
                  width: "100%",
                  textAlign: "left",
                  padding: "0.375rem 0.625rem",
                  background: "none",
                  border: "none",
                  cursor: "pointer",
                  fontSize: "0.8125rem",
                  color: "var(--cds-text-primary)",
                  fontFamily: entry.directory ? "inherit" : "var(--app-font-mono)",
                }}
                className="cds--list-box__menu-item"
                onClick={() => {
                  if (entry.directory) void browse(entry.path)
                  else {
                    onChange(entry.path)
                    setOpen(false)
                  }
                }}
              >
                <span style={{ marginRight: "0.5rem", fontSize: "0.75rem" }}>
                  {entry.directory ? "📁" : "📄"}
                </span>
                <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                  {entry.name}
                </span>
              </button>
            ))}
          </div>
        </div>
      </Modal>
    </div>
  )
}
