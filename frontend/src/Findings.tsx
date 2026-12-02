import { type ReactNode, useContext, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react"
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
} from "./ds"
import { ChevronDown } from "./icons"
import { api, type Data } from "./api"
import { Context } from "./context"
import { exportFindingsFile, type ExportFormat, type FindingGroup } from "./findingsExport"
import { Empty, Panel, SelectField, Status, TextField } from "./ui"

import {
  extractHighlightTokens,
  extractKeyFacts,
  findingGroup,
  renderHighlightedLine,
  type SourceSnippet,
} from "./findingsHelpers"

export { findingGroup }

export function Findings({
  report,
  rules,
  heading = "Issues",
  embedded = false,
  runId,
}: {
  report: Data
  rules: Data[]
  heading?: string
  embedded?: boolean
  runId?: string
}) {
  const appCtx = useContext(Context)
  const projectId = appCtx?.project?.id
  const projectRoot = appCtx?.project?.root || ""
  const defaultBaselinePath = projectRoot
    ? `${projectRoot.replace(/\/+$/, "")}/.odoo-migrator/baseline.json`
    : ".odoo-migrator/baseline.json"
  const prefsKey = `migrator-findings-prefs:${projectId || "default"}`
  const readPrefs = () => {
    try {
      const raw = localStorage.getItem(prefsKey)
      return raw ? JSON.parse(raw) : {}
    } catch {
      return {}
    }
  }
  const initialPrefs = readPrefs()
  const [query, setQuery] = useState<string>(() => initialPrefs.query || "")
  const [filters, setFilters] = useState<Record<string, string>>(() => initialPrefs.filters || {})
  const [filtersOpen, setFiltersOpen] = useState<boolean>(false)
  const [groupBy, setGroupBy] = useState<string>(() =>
    initialPrefs.groupBy === "rule" ? "" : (initialPrefs.groupBy || ""),
  )

  useEffect(() => {
    const p = readPrefs()
    setQuery(p.query || "")
    setFilters(p.filters || {})
    setFiltersOpen(false)
    setGroupBy(p.groupBy === "rule" ? "" : (p.groupBy || ""))
  }, [prefsKey])

  useEffect(() => {
    try {
      localStorage.setItem(prefsKey, JSON.stringify({ query, filters, filtersOpen, groupBy }))
    } catch {}
  }, [prefsKey, query, filters, filtersOpen, groupBy])
  const [collapsedGroups, setCollapsedGroups] = useState<Record<string, boolean>>({})
  const [page, setPage] = useState(0)
  const [selected, setSelected] = useState<Data>()
  const [drawerItem, setDrawerItem] = useState<Data>()
  const [drawerClosing, setDrawerClosing] = useState(false)
  const [sourceState, setSourceState] = useState<{ loading: boolean; data?: SourceSnippet }>({ loading: false })
  const [copied, setCopied] = useState(false)
  const [exportOpen, setExportOpen] = useState(false)
  const [exportPos, setExportPos] = useState<{ top: number; left: number; minWidth: number }>({ top: 0, left: 0, minWidth: 168 })
  const [baselineTarget, setBaselineTarget] = useState<"all" | Data | null>(null)
  const [baselineReason, setBaselineReason] = useState("")
  const [baselineBusy, setBaselineBusy] = useState(false)
  const [baselineNotice, setBaselineNotice] = useState<{ message: string; fingerprint?: string } | null>(null)
  const [baselineError, setBaselineError] = useState("")

  async function copyTextToClipboard(text: string): Promise<void> {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text)
      return
    }
    const ta = document.createElement("textarea")
    ta.value = text
    ta.style.position = "fixed"
    ta.style.left = "-9999px"
    document.body.appendChild(ta)
    ta.select()
    const ok = document.execCommand("copy")
    ta.remove()
    if (!ok) throw new Error("Clipboard access unavailable")
  }

  const exportBtnRef = useRef<HTMLDivElement>(null)
  const exportMenuRef = useRef<HTMLUListElement>(null)

  useLayoutEffect(() => {
    if (!exportOpen || !exportBtnRef.current) return
    const update = () => {
      if (!exportBtnRef.current) return
      const r = exportBtnRef.current.getBoundingClientRect()
      setExportPos({ top: r.bottom + 4, left: Math.max(8, r.right - 180), minWidth: 180 })
    }
    update()
    window.addEventListener("scroll", update, true)
    window.addEventListener("resize", update)
    return () => {
      window.removeEventListener("scroll", update, true)
      window.removeEventListener("resize", update)
    }
  }, [exportOpen])

  useEffect(() => {
    if (!exportOpen) return
    const onDown = (e: MouseEvent) => {
      const target = e.target as Node
      if (exportBtnRef.current?.contains(target) || exportMenuRef.current?.contains(target)) return
      setExportOpen(false)
    }
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setExportOpen(false)
    }
    document.addEventListener("mousedown", onDown)
    document.addEventListener("keydown", onKey)
    return () => {
      document.removeEventListener("mousedown", onDown)
      document.removeEventListener("keydown", onKey)
    }
  }, [exportOpen])

  useEffect(() => {
    if (selected) {
      setDrawerClosing(false)
      setDrawerItem(selected)
      return
    }
    if (!drawerItem) return
    setDrawerClosing(true)
    const timer = window.setTimeout(() => {
      setDrawerItem(undefined)
      setDrawerClosing(false)
    }, 180)
    return () => window.clearTimeout(timer)
  }, [selected])

  const findings: Data[] = report.findings || []
  const moduleName = (f: Data) => f.metadata?.module || f.file_path.split("/")[0]
  const value = (f: Data, key: string) =>
    key === "group" ? findingGroup(f) : key === "module" ? moduleName(f) : f[key]

  useEffect(() => {
    setCopied(false)
    if (!selected || !projectId || !selected.file_path) {
      setSourceState({ loading: false })
      return
    }
    let cancelled = false
    setSourceState({ loading: true })
    const mod = selected.metadata?.module || selected.target_context?.source_provider || ""
    const line = selected.start_line || selected.target_context?.source_line || 1
    const endLine = selected.end_line || selected.target_context?.source_end_line || line
    const qs = new URLSearchParams({
      file: String(selected.file_path),
      module: String(mod),
      line: String(line),
      end_line: String(endLine),
      context: "5",
    })
    api<SourceSnippet>(`/projects/${projectId}/source?${qs.toString()}`)
      .then((data) => {
        if (!cancelled) setSourceState({ loading: false, data })
      })
      .catch(() => {
        if (!cancelled) setSourceState({ loading: false })
      })
    return () => {
      cancelled = true
    }
  }, [selected, projectId])

  useEffect(() => {
    if (!selected) return
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") setSelected(undefined)
    }
    window.addEventListener("keydown", onKeyDown)
    return () => window.removeEventListener("keydown", onKeyDown)
  }, [selected])

  const filtered = useMemo(() => {
    return findings.filter((f) => {
      if (!filters.status && f.status === "waived") return false
      return (
        (!query ||
          [f.title, f.rule_id, f.file_path, f.message]
            .join(" ")
            .toLowerCase()
            .includes(query.toLowerCase())) &&
        Object.entries(filters).every(([key, val]) => !val || value(f, key) === val)
      )
    })
  }, [findings, query, filters])

  const limit = 25
  const pages = Math.max(1, Math.ceil(filtered.length / limit))
  const current = Math.min(page, pages - 1)
  const grouped = useMemo<FindingGroup[]>(() => {
    if (!groupBy) return []
    const impactRank: Record<string, number> = { blocker: 0, security: 1, behavior: 2, deprecation: 3 }
    const pickTopImpact = (items: Data[]) =>
      items.reduce(
        (best, item) => ((impactRank[item.impact] ?? 99) < (impactRank[best] ?? 99) ? item.impact : best),
        items[0]?.impact || "",
      )
    const map = new Map<string, { key: string; label: string; subtitle?: string; items: Data[] }>()
    for (const f of filtered) {
      let key = ""
      let label = ""
      let subtitle: string | undefined
      if (groupBy === "module" || groupBy === "module_file") {
        key = moduleName(f) || "(unknown module)"
        label = key
      } else if (groupBy === "finding") {
        const msg = (f.message || f.title || "").trim() || "(no message)"
        key = msg
        label = msg
      } else if (groupBy === "file") {
        const mod = moduleName(f)
        key = f.file_path.startsWith(`${mod}/`) || !mod ? f.file_path : `${mod}/${f.file_path}`
        label = key
      } else if (groupBy === "impact") {
        key = f.impact || "unknown"
        label = key
      }
      const existing = map.get(key)
      if (existing) {
        existing.items.push(f)
      } else {
        map.set(key, { key, label, subtitle, items: [f] })
      }
    }
    const groups: FindingGroup[] = Array.from(map.values()).map((g) => {
      const topImpact = pickTopImpact(g.items)
      if (groupBy !== "module_file") {
        return { ...g, topImpact }
      }
      const fileMap = new Map<string, Data[]>()
      for (const f of g.items) {
        const rawPath = String(f.file_path || "(unknown file)")
        const rel = rawPath.startsWith(`${g.key}/`) ? rawPath.slice(g.key.length + 1) : rawPath
        const arr = fileMap.get(rel)
        if (arr) arr.push(f)
        else fileMap.set(rel, [f])
      }
      const subgroups: FindingGroup[] = Array.from(fileMap.entries())
        .map(([fileLabel, items]) => ({
          key: `${g.key}::${fileLabel}`,
          label: fileLabel,
          topImpact: pickTopImpact(items),
          items,
        }))
        .sort((a, b) => a.label.localeCompare(b.label))
      return { ...g, topImpact, subtitle: `${subgroups.length} files`, subgroups }
    })
    if (groupBy === "module" || groupBy === "module_file" || groupBy === "file") {
      groups.sort((a, b) => a.label.localeCompare(b.label))
    } else {
      groups.sort((a, b) => b.items.length - a.items.length || a.label.localeCompare(b.label))
    }
    return groups
  }, [filtered, groupBy])
  const rule = rules.find((r) => r.rule_id === selected?.rule_id)
  const highlightTokens = useMemo(() => (selected ? extractHighlightTokens(selected) : []), [selected])
  const keyFacts = useMemo(() => (selected ? extractKeyFacts(selected, highlightTokens) : []), [selected, highlightTokens])

  const activeFilterCount = Object.values(filters).filter(Boolean).length
  const hasActiveFilters = Boolean(query || activeFilterCount > 0)
  const blockerCount = findings.filter((f) => f.impact === "blocker" && f.confidence === "confirmed").length

  const content = (
    <>
        {/* Search & Multi-Attribute Filter Bar */}
        <div className="findings-toolbar">
          <div className="findings-toolbar-primary">
            <TextField
              label="Search issues (module, file, or issue)"
              size="sm"
              value={query}
              onChange={(v) => {
                setQuery(v)
                setPage(0)
              }}
            />
            <SelectField
              label="Group by"
              size="sm"
              value={groupBy}
              onChange={(v) => {
                setGroupBy(v)
                setCollapsedGroups({})
                setPage(0)
              }}
              options={[
                ["", "None"],
                ["module", "Module"],
                ["module_file", "Module > File"],
                ["finding", "Error / Issue"],
                ["file", "File"],
                ["impact", "Impact"],
              ]}
            />
            <div style={{ display: "flex", alignItems: "center", gap: "0.35rem" }}>
              <Button
                size="sm"
                kind={filtersOpen || activeFilterCount > 0 ? "tertiary" : "ghost"}
                onClick={() => setFiltersOpen((v) => !v)}
              >
                {activeFilterCount > 0 ? `Filters (${activeFilterCount})` : filtersOpen ? "Hide filters" : "Filters"}
              </Button>
              {hasActiveFilters && (
                <Button
                  size="sm"
                  kind="ghost"
                  onClick={() => {
                    setQuery("")
                    setFilters({})
                    setPage(0)
                  }}
                >
                  Reset
                </Button>
              )}
              <div ref={exportBtnRef} style={{ position: "relative" }}>
                <Button
                  size="sm"
                  kind="tertiary"
                  disabled={!filtered.length}
                  onClick={() => setExportOpen((v) => !v)}
                  style={{ display: "inline-flex", alignItems: "center", gap: "0.35rem", paddingInline: "0.75rem" }}
                >
                  <span>Export</span>
                  <ChevronDown size={14} />
                </Button>
                {exportOpen &&
                  createPortal(
                    <ul
                      ref={exportMenuRef}
                      role="menu"
                      aria-label="Export issues"
                      className="app-select__menu"
                      style={{ position: "fixed", top: exportPos.top, left: exportPos.left, minWidth: exportPos.minWidth }}
                    >
                      {(
                        [
                          ["md", "Markdown (.md)"],
                          ["csv", "CSV (.csv)"],
                          ["json", "JSON (.json)"],
                        ] as [ExportFormat, string][]
                      ).map(([fmt, label]) => (
                        <li
                          key={fmt}
                          role="menuitem"
                          className="app-select__option"
                          onClick={() => {
                            exportFindingsFile({
                              format: fmt,
                              projectName: appCtx?.project?.name || appCtx?.project?.id,
                              query,
                              filters,
                              groupBy,
                              filtered,
                              grouped,
                            })
                            setExportOpen(false)
                          }}
                        >
                          <span>{label}</span>
                        </li>
                      ))}
                      {Boolean(runId) && (
                          <li role="menuitem" className="app-select__option" onClick={() => setExportOpen(false)}>
                            <a
                              href={`/api/v1/runs/${runId}/executive-export`}
                              target="_blank"
                              rel="noreferrer"
                              style={{ color: "inherit", textDecoration: "none", display: "block", width: "100%" }}
                            >
                              Summary Report (HTML / PDF)
                            </a>
                          </li>
                      )}
                    </ul>,
                    document.body,
                  )}
              </div>
              {Boolean(projectId) && (report.findings || []).length > 0 && (
                <Button
                  size="sm"
                  kind="tertiary"
                  disabled={baselineBusy}
                  onClick={() => {
                    setBaselineNotice(null)
                    setBaselineError("")
                    setBaselineTarget("all")
                  }}
                >
                  Ignore all active
                </Button>
              )}
            </div>
          </div>
          {baselineNotice && (
            <div style={{ fontSize: "0.75rem", color: "var(--om-support-success, #24a148)", paddingTop: "0.35rem" }}>
              {baselineNotice.message}
            </div>
          )}

          {filtersOpen && (
            <div className="findings-filter-grid">
              {[
                ["module", "Module"],
                ["fix_policy", "Fix type"],
                ["group", "Category"],
                ["status", "Status"],
              ].map(([key, label]) => (
                <SelectField
                  key={key}
                  label={label}
                  size="sm"
                  value={filters[key] || ""}
                  onChange={(v) => {
                    setFilters({ ...filters, [key]: v })
                    setPage(0)
                  }}
                  options={[
                    ["", key === "status" ? "Active issues" : "All " + label],
                    ...Array.from(new Set(findings.map((f) => String(value(f, key)))))
                      .sort()
                      .map((v) => [v, v.replaceAll("_", " ")] as [string, string]),
                  ]}
                />
              ))}
            </div>
          )}
        </div>

        <div className="findings-status-bar">
          <span style={{ fontSize: "0.8125rem", color: "var(--om-text-secondary)" }}>
            Showing <strong style={{ color: "var(--om-text-primary)" }}>{filtered.length}</strong> matching issues
            {groupBy ? ` in ${grouped.length} groups` : ""}
            {report.summary?.total_waived ? ` · ${report.summary.total_waived} ignored` : ""}
          </span>
          {groupBy ? (
            <div style={{ display: "flex", gap: "0.25rem" }}>
              <Button
                size="sm"
                kind="ghost"
                onClick={() => setCollapsedGroups({})}
              >
                Expand all
              </Button>
              <Button
                size="sm"
                kind="ghost"
                onClick={() => {
                  const all: Record<string, boolean> = {}
                  grouped.forEach((g) => {
                    all[g.key] = true
                    g.subgroups?.forEach((sg) => { all[sg.key] = true })
                  })
                  setCollapsedGroups(all)
                }}
              >
                Collapse all
              </Button>
            </div>
          ) : (
            <span style={{ fontSize: "0.75rem", color: "var(--om-text-secondary)" }}>
              Page {current + 1} of {pages}
            </span>
          )}
        </div>

        {!filtered.length ? (
          !hasActiveFilters && report.summary?.total_waived > 0 ? (
            <Empty
              title="All remaining issues are ignored"
              action={
                <Button
                  size="sm"
                  kind="tertiary"
                  onClick={() => {
                    setFilters((f) => ({ ...f, status: "waived" }))
                    setPage(0)
                  }}
                >
                  Show ignored issues ({report.summary.total_waived})
                </Button>
              }
            >
              No active issues remain in the analyzed scope; {report.summary.total_waived} acknowledged issue(s) are suppressed by your ignore list.
            </Empty>
          ) : (
            <Empty title="No matching issues">
              {hasActiveFilters
                ? "Try adjusting your search query or resetting filters."
                : "No issues detected in the analyzed scope."}
            </Empty>
          )
        ) : (() => {
          const formatFixType = (policy?: string) => (policy === "safe_auto" ? "Auto-fix" : "Manual")

          const renderCompactRows = (items: Data[], showLocation: boolean) => (
            <div className="finding-compact-list">
              {items.map((f, i) => (
                <div
                  key={(f.fingerprint || "") + i}
                  className="finding-compact-row"
                >
                  <code className="finding-line-pill" title={`${f.file_path}:${f.start_line}`}>
                    {showLocation ? `${f.file_path}:${f.start_line}` : `Line ${f.start_line}`}
                  </code>
                  <Status value={f.impact} />
                  <span className="finding-compact-msg" title={f.message || f.title}>
                    {f.message || f.title}
                  </span>
                  <Tag
                    type={f.fix_policy === "safe_auto" ? "green" : "cool-gray"}
                    size="sm"
                    style={{ margin: 0 }}
                  >
                    {formatFixType(f.fix_policy)}
                  </Tag>
                  <Button
                    size="sm"
                    kind="ghost"
                    onClick={() => setSelected(f)}
                  >
                    Details
                  </Button>
                </div>
              ))}
            </div>
          )

          const renderTable = (items: Data[]) => (
            <TableContainer style={{ padding: 0 }}>
              <Table size="sm">
                <TableHead>
                  <TableRow>
                    {[
                      "Impact",
                      "Location",
                      "Issue",
                      "Fix type",
                      "",
                    ].map((t) => (
                      <TableHeader key={t} style={{ fontSize: "0.75rem", textTransform: "none" }}>
                        {t}
                      </TableHeader>
                    ))}
                  </TableRow>
                </TableHead>
                <TableBody>
                  {items.map((f, i) => (
                    <TableRow key={(f.fingerprint || "") + i}>
                      <TableCell style={{ verticalAlign: "middle" }}>
                        <Status value={f.impact} />
                      </TableCell>
                      <TableCell style={{ verticalAlign: "middle" }}>
                        <div style={{ fontWeight: 600, fontSize: "0.8125rem", color: "var(--om-text-primary)" }}>
                          {moduleName(f)}
                        </div>
                        <div
                          className="finding-file-path"
                          title={`${f.file_path}:${f.start_line}`}
                        >
                          {f.file_path}:{f.start_line}
                        </div>
                      </TableCell>
                      <TableCell style={{ verticalAlign: "middle" }}>
                        <div className="finding-error-message" title={f.message || f.title}>
                          {f.message || f.title}
                        </div>
                      </TableCell>
                      <TableCell style={{ verticalAlign: "middle" }}>
                        <Tag
                          type={f.fix_policy === "safe_auto" ? "green" : "cool-gray"}
                          size="sm"
                          style={{ margin: 0 }}
                        >
                          {formatFixType(f.fix_policy)}
                        </Tag>
                      </TableCell>
                      <TableCell style={{ verticalAlign: "middle", textAlign: "right" }}>
                        <Button
                          size="sm"
                          kind="ghost"
                          onClick={(e) => {
                            e.stopPropagation()
                            setSelected(f)
                          }}
                        >
                          Details
                        </Button>
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </TableContainer>
          )

          if (groupBy) {
            return (
              <div className="finding-groups-list">
                {grouped.map((g) => {
                  const isCollapsed = Boolean(collapsedGroups[g.key])
                  return (
                    <div key={g.key} className="finding-group-card">
                      <button
                        type="button"
                        className="finding-group-header"
                        aria-expanded={!isCollapsed}
                        onClick={() =>
                          setCollapsedGroups((prev) => ({ ...prev, [g.key]: !prev[g.key] }))
                        }
                      >
                        <div className="finding-group-title-wrap">
                          <span className="finding-group-chevron">{isCollapsed ? "▸" : "▾"}</span>
                          <span className="finding-group-title">{g.label}</span>
                          {g.subtitle && <span className="finding-group-subtitle">{g.subtitle}</span>}
                        </div>
                        <div className="finding-group-badges">
                          {g.topImpact && <Status value={g.topImpact} />}
                          <Tag type="cool-gray" size="sm" style={{ margin: 0 }}>
                            {g.items.length}
                          </Tag>
                        </div>
                      </button>
                      {!isCollapsed && (
                        g.subgroups ? (
                          <div className="finding-subgroup-wrap">
                            {g.subgroups.map((sg) => {
                              const subCollapsed = Boolean(collapsedGroups[sg.key])
                              return (
                                <div key={sg.key} className="finding-subgroup-block">
                                  <button
                                    type="button"
                                    className="finding-subgroup-header"
                                    aria-expanded={!subCollapsed}
                                    onClick={() =>
                                      setCollapsedGroups((prev) => ({ ...prev, [sg.key]: !prev[sg.key] }))
                                    }
                                  >
                                    <div className="finding-group-title-wrap">
                                      <span className="finding-group-chevron">{subCollapsed ? "▸" : "▾"}</span>
                                      <code className="finding-subgroup-title">{sg.label}</code>
                                    </div>
                                    <div className="finding-group-badges">
                                      {sg.topImpact && <Status value={sg.topImpact} />}
                                      <Tag type="cool-gray" size="sm" style={{ margin: 0 }}>
                                        {sg.items.length}
                                      </Tag>
                                    </div>
                                  </button>
                                  {!subCollapsed && renderCompactRows(sg.items, false)}
                                </div>
                              )
                            })}
                          </div>
                        ) : renderCompactRows(g.items, groupBy !== "file")
                      )}
                    </div>
                  )
                })}
              </div>
            )
          }

          return renderTable(filtered.slice(current * limit, (current + 1) * limit))
        })()}

        {/* Pagination bar (flat mode) */}
        {!groupBy && pages > 1 && (
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", paddingTop: "0.5rem" }}>
            <Button
              size="sm"
              kind="ghost"
              disabled={current === 0}
              onClick={() => setPage(current - 1)}
            >
              ← Previous
            </Button>
            <span style={{ fontSize: "0.8125rem", color: "var(--om-text-secondary)" }}>
              Page {current + 1} of {pages}
            </span>
            <Button
              size="sm"
              kind="ghost"
              disabled={current + 1 >= pages}
              onClick={() => setPage(current + 1)}
            >
              Next →
            </Button>
          </div>
        )}
    </>
  )

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "0.75rem" }}>
      {embedded ? (
        <div className="findings-embedded" style={{ display: "flex", flexDirection: "column", gap: "0.75rem" }}>{content}</div>
      ) : (
        <Panel
          className="findings-panel"
          title={heading}
          badge={
            <Tag type={blockerCount > 0 ? "red" : "cool-gray"} size="sm" style={{ margin: 0 }}>
              {blockerCount} Confirmed Blockers
            </Tag>
          }
          actions={
            hasActiveFilters ? (
              <Button
                size="sm"
                kind="ghost"
                onClick={() => {
                  setQuery("")
                  setFilters({})
                  setPage(0)
                }}
              >
                Reset active filters
              </Button>
            ) : undefined
          }
        >
          {content}
        </Panel>
      )}

      {/* 2. Context-preserving investigation drawer */}
      {drawerItem && ((selected) => {
        const selectedIdx = filtered.indexOf(selected)
        const prevFinding = selectedIdx > 0 ? filtered[selectedIdx - 1] : undefined
        const nextFinding = selectedIdx >= 0 && selectedIdx < filtered.length - 1 ? filtered[selectedIdx + 1] : undefined
        const mod = moduleName(selected)
        const locationLabel = selected.file_path.startsWith(`${mod}/`) || !mod
          ? `${selected.file_path}:${selected.start_line}`
          : `${mod}/${selected.file_path}:${selected.start_line}`
        const colNum = selected.target_context?.source_column
        const colStart = typeof colNum === "number" && colNum > 0 ? colNum : undefined
        const colEnd = typeof selected.target_context?.source_end_column === "number"
          ? selected.target_context.source_end_column
          : undefined
        const targetStart = sourceState.data?.target_start_line ?? selected.start_line
        const targetEnd = sourceState.data?.target_end_line ?? selected.end_line ?? targetStart
        const remediation =
          selected.target_context?.remediation ||
          selected.suggestion ||
          rule?.suggestion ||
          ""

        return (
          <>
            <div
              className={`finding-drawer-backdrop ${drawerClosing ? "is-closing" : "is-open"}`}
              onClick={() => setSelected(undefined)}
              aria-hidden="true"
            />
            <aside className={`finding-drawer ${drawerClosing ? "is-closing" : "is-open"}`} aria-label="Issue details">
            <div className="finding-drawer-header">
              <div>
                <h2>{selected.title || "Issue details"}</h2>
              </div>
              <div style={{ display: "flex", alignItems: "center", gap: "0.25rem", flexShrink: 0, flexWrap: "wrap" }}>
                {filtered.length > 1 && (
                  <>
                    <Button
                      size="sm"
                      kind="ghost"
                      disabled={!prevFinding}
                      onClick={() => prevFinding && setSelected(prevFinding)}
                      aria-label="Previous issue"
                    >
                      ← Prev
                    </Button>
                    <Button
                      size="sm"
                      kind="ghost"
                      disabled={!nextFinding}
                      onClick={() => nextFinding && setSelected(nextFinding)}
                      aria-label="Next issue"
                    >
                      Next →
                    </Button>
                  </>
                )}
                {Boolean(projectId) && (
                  <Button
                    size="sm"
                    kind="tertiary"
                    disabled={baselineBusy}
                    onClick={() => {
                      setBaselineNotice(null)
                      setBaselineError("")
                      setBaselineTarget(selected)
                    }}
                  >
                    Ignore issue
                  </Button>
                )}
                <Button size="sm" kind="ghost" onClick={() => setSelected(undefined)} aria-label="Close issue details">
                  Close
                </Button>
              </div>
            </div>

            <div className="finding-drawer-body">
              {baselineNotice && baselineNotice.fingerprint === (selected.fingerprint || selected.id) && (
                <div style={{ fontSize: "0.75rem", color: "var(--om-support-success, #24a148)" }}>
                  {baselineNotice.message}
                </div>
              )}
              {/* Compact badges */}
              <div className="finding-meta-strip">
                <Status value={selected.impact || ""} />
                <Tag
                  type={
                    selected.fix_policy === "safe_auto" && (selected.fix_risk || "mechanical") === "mechanical"
                      ? "green"
                      : "cool-gray"
                  }
                  size="sm"
                  style={{ margin: 0 }}
                >
                  {selected.fix_policy === "safe_auto" && (selected.fix_risk || "mechanical") === "mechanical"
                    ? "Auto-fixable (safe)"
                    : "Manual fix"}
                </Tag>
                {selected.scope && selected.scope !== "runtime" && (
                  <Tag type="cool-gray" size="sm" style={{ margin: 0 }}>
                    {selected.scope}
                  </Tag>
                )}
              </div>

              {/* Location + Copy */}
              <div className="finding-location-bar">
                <code className="finding-location-path" title={sourceState.data?.resolved_path || locationLabel}>
                  {locationLabel}
                  {typeof colNum === "number" && colNum > 0 ? `:${colNum}` : ""}
                </code>
                <Button
                  size="sm"
                  kind="ghost"
                  onClick={() => {
                    navigator.clipboard?.writeText(locationLabel).catch(() => {})
                    setCopied(true)
                    setTimeout(() => setCopied(false), 1500)
                  }}
                >
                  {copied ? "Copied" : "Copy"}
                </Button>
              </div>

              {/* Source code preview with highlighted line & offending token */}
              <div className="finding-code-card">
                <div className="finding-code-card-head">
                  <span>Source context</span>
                  <span>
                    Line {selected.start_line}
                    {selected.end_line && selected.end_line > selected.start_line ? `–${selected.end_line}` : ""}
                  </span>
                </div>
                {sourceState.loading ? (
                  <div className="finding-code-empty">Loading source lines…</div>
                ) : sourceState.data?.found && sourceState.data.lines.length > 0 ? (
                  <div className="finding-code-scroll" role="region" aria-label="Source code snippet">
                    {sourceState.data.lines.map((entry) => {
                      const isTarget = entry.line >= targetStart && entry.line <= targetEnd
                      const useCol =
                        isTarget &&
                        entry.line === targetStart &&
                        targetStart === targetEnd
                      return (
                        <div
                          key={entry.line}
                          className={`finding-code-row${isTarget ? " is-target" : ""}`}
                        >
                          <span className="finding-code-ln">{entry.line}</span>
                          <code className="finding-code-text">
                            {renderHighlightedLine(
                              entry.text,
                              highlightTokens,
                              isTarget,
                              useCol ? colStart : undefined,
                              useCol ? colEnd : undefined,
                            )}
                          </code>
                        </div>
                      )
                    })}
                  </div>
                ) : (
                  <div className="finding-code-empty">
                    Source preview unavailable for this file path.
                  </div>
                )}
              </div>

              {/* Useful extracted symbols (Model, Field, Offending token, Replacement, XPath, etc.) */}
              {keyFacts.length > 0 && (
                <div className="finding-facts-grid">
                  {keyFacts.map((fact) => (
                    <div key={fact.label} className="finding-fact-item">
                      <span className="finding-fact-label">{fact.label}</span>
                      <code className={`finding-fact-value${fact.accent ? " is-accent" : ""}`}>
                        {fact.value}
                      </code>
                    </div>
                  ))}
                </div>
              )}

              {/* Concise issue & fix */}
              <div className="finding-section">
                <div className="finding-section-label">Problem</div>
                <p className="finding-message">{selected.message}</p>
              </div>

              {remediation && remediation !== selected.message && (
                <div className="finding-section">
                  <div className="finding-section-label">How to fix</div>
                  <div className="finding-fix-box">{remediation}</div>
                </div>
              )}
            </div>
          </aside>
          </>
        )
      })(drawerItem)}
      <Modal
        open={baselineTarget !== null}
        modalHeading={
          baselineTarget === "all"
            ? "Ignore all active issues"
            : "Ignore issue"
        }
        primaryButtonText={baselineBusy ? "Saving..." : "Ignore & hide on next scan"}
        secondaryButtonText="Cancel"
        primaryButtonDisabled={baselineBusy}
        onRequestClose={() => setBaselineTarget(null)}
        onRequestSubmit={async () => {
          if (!projectId || !baselineTarget) return
          setBaselineBusy(true)
          setBaselineError("")
          try {
            const targetFindings = baselineTarget === "all" ? (report.findings || []) : [baselineTarget]
            const migration = report.migration || {}
            const res = await api<{ path: string; entries_count: number }>(
              `/projects/${projectId}/baseline/waive`,
              {
                findings: targetFindings,
                reason: baselineReason.trim() || "Reviewed / Ignored",
                output: defaultBaselinePath,
                from_version: migration.from_version ?? 16,
                to_version: migration.to_version ?? 19,
                config_fingerprint: report.config_fingerprint || "",
                rule_set_fingerprint: report.rule_set_fingerprint || "",
              },
            )
            setBaselineNotice({
              message: `Ignored ${targetFindings.length} issue(s) (${res.entries_count} total in ignore list). Re-run Scan to hide them.`,
              fingerprint: baselineTarget === "all" ? undefined : (baselineTarget.fingerprint || baselineTarget.id),
            })
            setBaselineTarget(null)
          } catch (err) {
            setBaselineError(err instanceof Error ? err.message : String(err))
          } finally {
            setBaselineBusy(false)
          }
        }}
      >
        <div style={{ display: "flex", flexDirection: "column", gap: "0.75rem", paddingTop: "0.25rem" }}>
          {baselineError && (
            <div style={{ fontSize: "0.75rem", color: "var(--om-support-error, #da1e28)" }}>
              {baselineError}
            </div>
          )}
          <p style={{ margin: 0, fontSize: "0.8125rem", color: "var(--om-text-secondary)" }}>
            {baselineTarget === "all"
              ? `Ignore all ${(report.findings || []).length} active issues from this scan so future scans only highlight new regressions.`
              : `Ignore ${baselineTarget?.rule_id || "this issue"} (${baselineTarget?.file_path || ""}) on future scans.`}
          </p>
          <TextField
            label="Note (optional)"
            value={baselineReason}
            onChange={setBaselineReason}
            help="Saved in .odoo-migrator/baseline.json so your team knows why it was ignored."
          />
        </div>
      </Modal>
    </div>
  )
}
