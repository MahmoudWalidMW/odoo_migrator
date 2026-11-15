import { type ReactNode, useContext, useEffect, useMemo, useState } from "react"
import {
  Accordion,
  AccordionItem,
  Button,
  CodeSnippet,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableHeader,
  TableRow,
  Tag,
} from "@carbon/react"
import { api, type Data, pretty } from "./api"
import { Context } from "./context"
import { Empty, Panel, SelectField, Status, TextField } from "./ui"

type SourceLine = { line: number; text: string }
type SourceSnippet = {
  found: boolean
  path: string
  resolved_path?: string
  total_lines?: number
  start_line?: number
  end_line?: number
  target_start_line?: number
  target_end_line?: number
  lines: SourceLine[]
}

const TOKEN_KEYS = [
  "parameter",
  "param",
  "attribute",
  "attr",
  "symbol",
  "marker",
  "tag",
  "field",
  "method",
  "key",
  "name",
] as const

const ARRAY_TOKEN_KEYS = ["params", "attributes", "keywords", "removed_params"] as const

function extractHighlightTokens(f: Data): string[] {
  const tokens = new Set<string>()
  const addToken = (val: unknown) => {
    if (typeof val !== "string") return
    const trimmed = val.trim()
    if (trimmed.length >= 2 && trimmed.length <= 80) tokens.add(trimmed)
  }

  const tc = f?.target_context
  if (tc && typeof tc === "object") {
    for (const k of TOKEN_KEYS) addToken(tc[k])
    for (const k of ARRAY_TOKEN_KEYS) {
      if (Array.isArray(tc[k])) tc[k].forEach(addToken)
    }
  }

  if (Array.isArray(f?.evidence)) {
    for (const ev of f.evidence) {
      const meta = ev?.metadata
      if (meta && typeof meta === "object") {
        for (const k of TOKEN_KEYS) addToken(meta[k])
        for (const k of ARRAY_TOKEN_KEYS) {
          if (Array.isArray(meta[k])) meta[k].forEach(addToken)
        }
      }
    }
  }

  // Fallback: extract quoted identifiers from message/title (e.g. 'states', `attrs`)
  for (const text of [f?.message, f?.title]) {
    if (typeof text !== "string") continue
    const matches = text.matchAll(/['`]([A-Za-z_][A-Za-z0-9_.-]{1,60})['`]/g)
    for (const m of matches) {
      if (m[1] && !m[1].includes("*")) addToken(m[1])
    }
  }

  return Array.from(tokens).sort((a, b) => b.length - a.length)
}

function escapeRegex(str: string): string {
  return str.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")
}

function renderHighlightedLine(
  text: string,
  tokens: string[],
  isTargetLine: boolean,
  colStart?: number,
  colEnd?: number,
): ReactNode {
  if (!isTargetLine || !text) return text || " "

  if (
    typeof colStart === "number" &&
    typeof colEnd === "number" &&
    colStart >= 0 &&
    colEnd > colStart &&
    colEnd <= text.length
  ) {
    return (
      <>
        {text.slice(0, colStart)}
        <mark className="finding-code-token">{text.slice(colStart, colEnd)}</mark>
        {text.slice(colEnd)}
      </>
    )
  }

  if (!tokens.length) return text
  const pattern = new RegExp(`(${tokens.map(escapeRegex).join("|")})`, "g")
  const parts = text.split(pattern)
  if (parts.length === 1) return text

  const tokenSet = new Set(tokens)
  return parts.map((part, idx) =>
    tokenSet.has(part) ? (
      <mark key={idx} className="finding-code-token">
        {part}
      </mark>
    ) : (
      part
    ),
  )
}

function extractKeyFacts(f: Data, tokens: string[]): Array<{ label: string; value: string; accent?: boolean }> {
  const tc = f?.target_context || {}
  const evMeta = (Array.isArray(f?.evidence) ? f.evidence[0]?.metadata : undefined) || {}
  const pick = (...keys: string[]) => {
    for (const k of keys) {
      if (tc[k] !== undefined && tc[k] !== null && tc[k] !== "") return tc[k]
      if (evMeta[k] !== undefined && evMeta[k] !== null && evMeta[k] !== "") return evMeta[k]
    }
    return undefined
  }
  const facts: Array<{ label: string; value: string; accent?: boolean }> = []
  const push = (label: string, val: unknown, accent = false) => {
    if (val === undefined || val === null || val === "") return
    const str = Array.isArray(val) ? val.filter(Boolean).join(", ") : String(val)
    if (str.trim()) facts.push({ label, value: str.trim(), accent })
  }

  const model = pick("model")
  const field = pick("field") || (evMeta.kind === "FIELD" ? pick("name") : undefined)
  const method = pick("method") || (evMeta.kind === "METHOD" ? pick("name") : undefined)
  push("Model", model)
  push("Field", field, true)
  push("Method", method)
  push("View / XML ID", pick("view_xmlid", "xml_id", "record_id"))
  const paramsVal = pick("params")
  const offending =
    pick("parameter", "param", "attribute", "attr", "symbol", "marker", "tag") ||
    (Array.isArray(paramsVal) ? paramsVal.join(", ") : paramsVal) ||
    tokens.find((t) => t !== field && t !== model && t !== method)
  if (offending && offending !== field && offending !== model) {
    push("Offending", offending, true)
  }
  push("Replacement", pick("replacement", "target_symbol", "new_name"), true)
  push("XPath", pick("xpath"))
  return facts
}

export function findingGroup(f: Data) {
  if (f.scope === "test") return "test_only"
  if (f.scope === "demo") return "demo_only"
  if (["vendor", "description", "generated"].includes(f.scope)) return "vendor_description"
  if (f.impact === "blocker" && f.confidence === "confirmed") return "confirmed_blockers"
  if (f.fix_policy === "safe_auto" && f.fix_risk === "mechanical") return "safe_fixes_available"
  if (["behavior", "security"].includes(f.impact)) return "behavior_security_review"
  if (f.impact === "deprecation") return "deprecations"
  if (["high", "confirmed"].includes(f.confidence)) return "high_confidence_review"
  return "low_confidence"
}

export function Findings({
  report,
  rules,
  heading = "Findings",
  embedded = false,
}: {
  report: Data
  rules: Data[]
  heading?: string
  embedded?: boolean
}) {
  const appCtx = useContext(Context)
  const projectId = appCtx?.project?.id
  const [query, setQuery] = useState("")
  const [filters, setFilters] = useState<Record<string, string>>({})
  const [filtersOpen, setFiltersOpen] = useState(false)
  const [groupBy, setGroupBy] = useState<string>("")
  const [collapsedGroups, setCollapsedGroups] = useState<Record<string, boolean>>({})
  const [page, setPage] = useState(0)
  const [selected, setSelected] = useState<Data>()
  const [sourceState, setSourceState] = useState<{ loading: boolean; data?: SourceSnippet }>({ loading: false })
  const [copied, setCopied] = useState(false)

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
  const grouped = useMemo(() => {
    if (!groupBy) return []
    const impactRank: Record<string, number> = { blocker: 0, security: 1, behavior: 2, deprecation: 3 }
    const map = new Map<string, { key: string; label: string; subtitle?: string; items: Data[] }>()
    for (const f of filtered) {
      let key = ""
      let label = ""
      let subtitle: string | undefined
      if (groupBy === "module") {
        key = moduleName(f) || "(unknown module)"
        label = key
      } else if (groupBy === "finding") {
        const msg = (f.message || f.title || "").trim() || "(no message)"
        key = msg
        label = msg
        subtitle = f.rule_id
      } else if (groupBy === "rule") {
        key = f.rule_id || "(unknown rule)"
        label = f.title ? `${key} — ${f.title}` : key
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
    const groups = Array.from(map.values()).map((g) => {
      const topImpact = g.items.reduce(
        (best, item) => ((impactRank[item.impact] ?? 99) < (impactRank[best] ?? 99) ? item.impact : best),
        g.items[0]?.impact || "",
      )
      return { ...g, topImpact }
    })
    if (groupBy === "module" || groupBy === "file") {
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
              label="Search findings (rule ID, file, or keyword)"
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
                ["finding", "Error / Finding"],
                ["rule", "Rule ID"],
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
            </div>
          </div>

          {filtersOpen && (
            <div className="findings-filter-grid">
              {[
                ["module", "Module"],
                ["file_path", "File"],
                ["rule_id", "Rule ID"],
                ["group", "Group / Category"],
                ["confidence", "Confidence"],
                ["fix_policy", "Fix policy"],
                ["status", "Waiver Status"],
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
                    ["", key === "status" ? "Active findings" : "All " + label],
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
          <span style={{ fontSize: "0.8125rem", color: "var(--cds-text-secondary)" }}>
            Showing <strong style={{ color: "var(--cds-text-primary)" }}>{filtered.length}</strong> matching issues
            {groupBy ? ` in ${grouped.length} groups` : ""}
            {report.summary?.total_waived ? ` · ${report.summary.total_waived} waived via baseline` : ""}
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
                  grouped.forEach((g) => { all[g.key] = true })
                  setCollapsedGroups(all)
                }}
              >
                Collapse all
              </Button>
            </div>
          ) : (
            <span style={{ fontSize: "0.75rem", color: "var(--cds-text-secondary)" }}>
              Page {current + 1} of {pages}
            </span>
          )}
        </div>

        {!filtered.length ? (
          <Empty title="No matching findings">
            {hasActiveFilters
              ? "Try adjusting your search query or resetting filters."
              : "No issues detected in the analyzed scope."}
          </Empty>
        ) : (() => {
          const renderTable = (items: Data[]) => (
            <TableContainer style={{ padding: 0 }}>
              <Table size="sm">
                <TableHead>
                  <TableRow>
                    {[
                      "Impact",
                      "Confidence",
                      "Location",
                      "Rule & finding",
                      "Fix policy",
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
                    <TableRow
                      key={(f.fingerprint || "") + i}
                      onClick={() => setSelected(f)}
                      style={{ cursor: "pointer" }}
                    >
                      <TableCell style={{ verticalAlign: "middle" }}>
                        <Status value={f.impact} />
                      </TableCell>
                      <TableCell style={{ verticalAlign: "middle", fontFamily: "var(--app-font-mono)", fontSize: "0.8125rem", color: "var(--cds-text-secondary)" }}>
                        {f.confidence}
                      </TableCell>
                      <TableCell style={{ verticalAlign: "middle" }}>
                        <div style={{ fontWeight: 600, fontSize: "0.8125rem", color: "var(--cds-text-primary)" }}>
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
                          {f.fix_policy}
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
                          Investigate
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
                          {g.subtitle && <code className="finding-group-subtitle">{g.subtitle}</code>}
                        </div>
                        <div className="finding-group-badges">
                          {g.topImpact && <Status value={g.topImpact} />}
                          <Tag type="cool-gray" size="sm" style={{ margin: 0 }}>
                            {g.items.length}
                          </Tag>
                        </div>
                      </button>
                      {!isCollapsed && renderTable(g.items)}
                    </div>
                  )
                })}
              </div>
            )
          }

          return renderTable(filtered.slice(current * limit, (current + 1) * limit))
        })()}

        {/* Pagination bar (flat mode) */}
        {!groupBy && (
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", paddingTop: "0.5rem" }}>
            <Button
              size="sm"
              kind="ghost"
              disabled={current === 0}
              onClick={() => setPage(current - 1)}
            >
              ← Previous
            </Button>
            <span style={{ fontSize: "0.8125rem", color: "var(--cds-text-secondary)" }}>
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
      {selected && (() => {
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
        const ruleWhy =
          (rule?.explanation && rule.explanation !== selected.message ? rule.explanation : "") ||
          (selected.explanation && selected.explanation !== selected.message ? selected.explanation : "")

        return (
          <aside className="finding-drawer" aria-label="Finding details">
            <div className="finding-drawer-header">
              <div>
                <div className="finding-drawer-kicker">{selected.rule_id}</div>
                <h2>{selected.title || "Finding details"}</h2>
              </div>
              <Button size="sm" kind="ghost" onClick={() => setSelected(undefined)} aria-label="Close finding details">
                Close
              </Button>
            </div>

            <div className="finding-drawer-body">
              {/* Compact badges */}
              <div className="finding-meta-strip">
                <Status value={selected.impact || ""} />
                <Tag type="cool-gray" size="sm" style={{ margin: 0 }}>
                  {selected.confidence || "—"}
                </Tag>
                <Tag type={selected.fix_policy === "safe_auto" ? "green" : "cool-gray"} size="sm" style={{ margin: 0 }}>
                  {selected.fix_policy === "safe_auto" ? "Auto-fixable" : "Manual fix"}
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

              {/* Progressive disclosure for background & raw debug data */}
              {(ruleWhy || selected.evidence || selected.target_context) && (
                <Accordion className="wb-investigate-accordion">
                  {ruleWhy && (
                    <AccordionItem title="Rule background">
                      <p style={{ margin: 0, fontSize: "0.8125rem", color: "var(--cds-text-secondary)", lineHeight: 1.5 }}>
                        {ruleWhy}
                      </p>
                    </AccordionItem>
                  )}
                  {(selected.evidence || selected.target_context) && (
                    <AccordionItem title="Raw diagnostic data">
                      <CodeSnippet type="multi">
                        {pretty({
                          ...(selected.evidence ? { evidence: selected.evidence } : {}),
                          ...(selected.target_context ? { target_context: selected.target_context } : {}),
                        })}
                      </CodeSnippet>
                    </AccordionItem>
                  )}
                </Accordion>
              )}
            </div>
          </aside>
        )
      })()}
    </div>
  )
}
