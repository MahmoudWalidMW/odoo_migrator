import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react"
import { createPortal } from "react-dom"
import {
  Button,
  Modal,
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
} from "./ds"
import { ArrowRight, Checkmark, CheckmarkFilled, ChevronDown, ErrorFilled, InformationFilled, WarningFilled } from "./icons"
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
    info: <InformationFilled size={20} style={{ color: "var(--om-support-info)" }} />,
    warning: <WarningFilled size={20} style={{ color: "var(--om-support-warning)" }} />,
    error: <ErrorFilled size={20} style={{ color: "var(--om-support-error)" }} />,
    success: <CheckmarkFilled size={20} style={{ color: "var(--om-support-success)" }} />,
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
  className,
}: {
  title?: string
  subtitle?: string
  children: ReactNode
  actions?: ReactNode
  badge?: ReactNode
  compact?: boolean
  className?: string
}) {
  return (
    <section className={`panel-card${className ? ` ${className}` : ""}`}>
      {title && (
        <div
          className="panel-header"
          style={{
            padding: compact ? "0.625rem 0.875rem" : "0.75rem 1rem",
          }}
        >
          <div style={{ display: "flex", alignItems: "center", gap: "0.5rem", minWidth: 0, flexWrap: "wrap" }}>
            <h3
              style={{
                margin: 0,
                fontSize: compact ? "0.875rem" : "0.9375rem",
                fontWeight: 600,
                color: "var(--om-text-primary)",
                lineHeight: 1.25,
              }}
            >
              {title}
            </h3>
            {badge}
            {subtitle && (
              <span style={{ fontSize: "0.75rem", color: "var(--om-text-secondary)" }}>
                · {subtitle}
              </span>
            )}
          </div>
          {actions && <div style={{ display: "flex", alignItems: "center", gap: "0.5rem", flexShrink: 0 }}>{actions}</div>}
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
  const isInfo = ["ready to apply", "ready_to_apply"].includes(normalized)
  const isWarning = ["queued", "running", "manual", "manual_review", "waived", "stale", "warning", "not run"].includes(normalized)

  const tagType = isSuccess
    ? "green"
    : isDanger
    ? "red"
    : isInfo
    ? "blue"
    : isWarning
    ? "warm-gray"
    : "cool-gray"

  const label = normalized === "ready_to_apply"
    ? "Ready to apply"
    : normalized === "manual_review"
    ? "Manual review required"
    : value.replaceAll("_", " ")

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
  compact = false,
}: {
  title?: string
  children: ReactNode
  action?: ReactNode
  compact?: boolean
}) {
  return (
    <Tile
      style={{
        padding: compact ? "1.25rem 1.5rem" : "2.5rem 1.5rem",
        textAlign: "center",
        backgroundColor: "var(--om-layer-01)",
        border: "1px solid var(--om-border-subtle-01)",
      }}
    >
      <div style={{ maxWidth: "28rem", margin: "0 auto", display: "flex", flexDirection: "column", gap: "0.5rem", alignItems: "center" }}>
        {title && (
          <h4 style={{ margin: 0, fontSize: "1rem", fontWeight: 600, color: "var(--om-text-primary)" }}>
            {title}
          </h4>
        )}
        <div style={{ fontSize: "0.875rem", color: "var(--om-text-secondary)", lineHeight: 1.5 }}>{children}</div>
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
  size = "md",
  readOnly = false,
  disabled = false,
}: {
  label: string
  value: string
  onChange?: (v: string) => void
  help?: string
  multiline?: boolean
  type?: string
  size?: "sm" | "md" | "lg"
  readOnly?: boolean
  disabled?: boolean
}) {
  const id = "field-" + label.toLowerCase().replace(/[^a-z0-9]+/g, "-")

  if (multiline) {
    return (
      <TextArea
        id={id}
        labelText={label}
        value={value}
        onChange={(e) => onChange?.(e.target.value)}
        readOnly={readOnly}
        disabled={disabled}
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
      onChange={(e) => onChange?.(e.target.value)}
      readOnly={readOnly}
      disabled={disabled}
      helperText={help}
      size={size}
    />
  )
}

export function SelectField({
  label,
  value,
  onChange,
  options,
  size = "md",
  hideLabel = false,
  id: customId,
  placeholder = "Select…",
  className = "",
}: {
  label: string
  value: string
  onChange: (v: string) => void
  options: [string, string][]
  size?: "sm" | "md" | "lg"
  hideLabel?: boolean
  id?: string
  placeholder?: string
  className?: string
}) {
  const [open, setOpen] = useState(false)
  const [menuStyle, setMenuStyle] = useState<React.CSSProperties>({})
  const rootRef = useRef<HTMLDivElement>(null)
  const triggerRef = useRef<HTMLButtonElement>(null)
  const menuRef = useRef<HTMLUListElement>(null)
  const id = customId || "select-" + label.toLowerCase().replace(/[^a-z0-9]+/g, "-")
  const selected = options.find(([v]) => v === value)
  const display = selected ? selected[1] : placeholder

  useLayoutEffect(() => {
    if (!open || !triggerRef.current) return
    const updatePos = () => {
      const rect = triggerRef.current?.getBoundingClientRect()
      if (!rect) return
      const spaceBelow = window.innerHeight - rect.bottom - 12
      const openUp = spaceBelow < 180 && rect.top > spaceBelow
      const maxH = Math.min(280, Math.max(120, openUp ? rect.top - 12 : spaceBelow))
      const left = Math.max(12, Math.min(rect.left, window.innerWidth - rect.width - 12))
      setMenuStyle({
        position: "fixed",
        left,
        minWidth: rect.width,
        maxWidth: Math.min(512, window.innerWidth - 24),
        maxHeight: maxH,
        ...(openUp ? { bottom: window.innerHeight - rect.top + 4, top: "auto" } : { top: rect.bottom + 4, bottom: "auto" }),
      })
    }
    updatePos()
    const onScroll = (e: Event) => {
      if (menuRef.current && menuRef.current.contains(e.target as Node)) return
      setOpen(false)
    }
    window.addEventListener("resize", updatePos)
    window.addEventListener("scroll", onScroll, true)
    return () => {
      window.removeEventListener("resize", updatePos)
      window.removeEventListener("scroll", onScroll, true)
    }
  }, [open])

  useEffect(() => {
    if (!open) return
    const onPointerDown = (e: MouseEvent) => {
      const target = e.target as Node
      if (
        rootRef.current &&
        !rootRef.current.contains(target) &&
        (!menuRef.current || !menuRef.current.contains(target))
      ) {
        setOpen(false)
      }
    }
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false)
    }
    document.addEventListener("mousedown", onPointerDown)
    document.addEventListener("keydown", onKeyDown)
    return () => {
      document.removeEventListener("mousedown", onPointerDown)
      document.removeEventListener("keydown", onKeyDown)
    }
  }, [open])

  return (
    <div ref={rootRef} className={`app-select app-select--${size} ${open ? "is-open" : ""} ${className}`.trim()}>
      {!hideLabel && (
        <label htmlFor={id} className="om--label">
          {label}
        </label>
      )}
      <div className="app-select__control">
        <button
          ref={triggerRef}
          id={id}
          type="button"
          value={value}
          aria-label={label}
          aria-haspopup="listbox"
          aria-expanded={open}
          className="app-select__trigger"
          onClick={() => setOpen((o) => !o)}
        >
          <span className={`app-select__value ${!selected ? "is-placeholder" : ""}`}>{display}</span>
          <ChevronDown size={16} className="app-select__chevron" />
        </button>
        {open &&
          createPortal(
            <ul ref={menuRef} role="listbox" aria-label={label} className="app-select__menu" style={menuStyle}>
              {options.map(([v, l]) => {
                const active = v === value
                return (
                  <li
                    key={v}
                    role="option"
                    aria-selected={active}
                    className={`app-select__option ${active ? "is-selected" : ""}`}
                    onClick={() => {
                      onChange(v)
                      setOpen(false)
                    }}
                  >
                    <span className="app-select__option-label">{l}</span>
                    {active && <Checkmark size={14} className="app-select__check" />}
                  </li>
                )
              })}
            </ul>,
            document.body
          )}
      </div>
    </div>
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
      <Table size="sm">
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
                  {key === "status"
                    ? <Status value={String(row[key] ?? "—")} />
                    : typeof row[key] === "object" ? JSON.stringify(row[key]) : String(row[key] ?? "—")}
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
  const inputId = "path-" + label.toLowerCase().replace(/[^a-z0-9]+/g, "-")

  async function handleBrowse() {
    try {
      const res = await api<{ path: string | null }>("/pick-folder")
      if (res && res.path) {
        onChange(res.path)
      }
    } catch {}
  }

  return (
    <div className="path-field" style={{ display: "flex", flexDirection: "column" }}>
      <label htmlFor={inputId} className="om--label">
        {label}
      </label>
      <div style={{ display: "flex", gap: "0.5rem", alignItems: "center" }}>
        <input
          id={inputId}
          aria-label={label}
          type="text"
          value={value}
          onChange={(e) => onChange(e.target.value)}
          className="om--text-input om--text-input--md"
          style={{ flex: 1, height: "2.5rem", backgroundColor: "var(--om-field-01)" }}
        />
        <Button
          size="md"
          kind="tertiary"
          onClick={() => void handleBrowse()}
          style={{ flexShrink: 0, height: "2.5rem", minHeight: "2.5rem" }}
        >
          Browse…
        </Button>
      </div>
      {help && (
        <span style={{ fontSize: "0.75rem", color: "var(--om-text-secondary)", marginTop: "0.125rem" }}>
          {help}
        </span>
      )}

    </div>
  )
}
