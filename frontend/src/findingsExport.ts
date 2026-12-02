import { type Data } from "./api"

export type ExportFormat = "md" | "csv" | "json"

export type FindingGroup = {
  key: string
  label: string
  subtitle?: string
  topImpact: string
  items: Data[]
  subgroups?: FindingGroup[]
}

export type FindingsExportOptions = {
  format: ExportFormat
  projectName?: string
  query: string
  filters: Record<string, string>
  groupBy: string
  filtered: Data[]
  grouped: FindingGroup[]
}

function moduleOf(f: Data): string {
  return String(f.module || f.file_path?.split("/")[0] || "")
}

function escapeMdCell(s: unknown): string {
  return String(s ?? "")
    .replace(/\r?\n+/g, " ")
    .replace(/\|/g, "\\|")
    .trim()
}

function escapeCsvCell(s: unknown): string {
  const str = String(s ?? "")
  if (/[",\r\n]/.test(str)) {
    return `"${str.replace(/"/g, '""')}"`
  }
  return str
}

function activeFiltersSummary(query: string, filters: Record<string, string>): Record<string, string> {
  const out: Record<string, string> = {}
  if (query.trim()) out.search = query.trim()
  for (const [k, v] of Object.entries(filters)) {
    if (v) out[k] = v
  }
  return out
}

function renderMdTable(items: Data[], includeModule: boolean): string[] {
  const headers = includeModule
    ? ["Module", "Priority", "Location", "Issue", "Suggested Fix"]
    : ["Priority", "Location", "Issue", "Suggested Fix"]
  const lines = [
    `| ${headers.join(" | ")} |`,
    `| ${headers.map(() => "---").join(" | ")} |`,
  ]
  for (const f of items) {
    const loc = f.start_line ? `${f.file_path}:${f.start_line}` : String(f.file_path || "")
    const row = [
      ...(includeModule ? [`\`${escapeMdCell(moduleOf(f) || "-")}\``] : []),
      escapeMdCell(f.impact || "compatibility"),
      `\`${escapeMdCell(loc)}\``,
      escapeMdCell(f.message || f.title),
      escapeMdCell(f.suggestion || ""),
    ]
    lines.push(`| ${row.join(" | ")} |`)
  }
  return lines
}

function toMarkdown(opts: FindingsExportOptions, exportedAt: string): string {
  const activeFilters = activeFiltersSummary(opts.query, opts.filters)
  const filterEntries = Object.entries(activeFilters)
  const lines: string[] = [
    `# Issues Report${opts.projectName ? ` — ${opts.projectName}` : ""}`,
    "",
    `- **Exported at:** ${exportedAt}`,
    `- **Matching issues:** ${opts.filtered.length}`,
    `- **Grouped by:** ${opts.groupBy || "None"}`,
    `- **Active filters:** ${filterEntries.length ? filterEntries.map(([k, v]) => `\`${k}=${v}\``).join(", ") : "None"}`,
    "",
  ]

  if (opts.groupBy && opts.grouped.length > 0) {
    lines.push(`**Groups:** ${opts.grouped.length}`, "")
    for (const g of opts.grouped) {
      lines.push(`## ${g.label} (${g.items.length})`)
      if (g.subtitle || g.topImpact) {
        const meta = [g.topImpact ? `Top impact: \`${g.topImpact}\`` : "", g.subtitle ? `Rule: \`${g.subtitle}\`` : ""]
          .filter(Boolean)
          .join(" · ")
        lines.push("", meta)
      }
      if (g.subgroups && g.subgroups.length > 0) {
        lines.push("")
        for (const sg of g.subgroups) {
          lines.push(`### ${sg.label} (${sg.items.length})`)
          if (sg.topImpact) lines.push("", `Top impact: \`${sg.topImpact}\``)
          lines.push("", ...renderMdTable(sg.items, false), "")
        }
      } else {
        lines.push("", ...renderMdTable(g.items, opts.groupBy !== "module"), "")
      }
    }
  } else {
    lines.push(...renderMdTable(opts.filtered, true), "")
  }

  return lines.join("\n")
}

function toCsv(opts: FindingsExportOptions): string {
  const hasGroups = Boolean(opts.groupBy && opts.grouped.length > 0)
  const hasSubgroups = hasGroups && opts.grouped.some((g) => Boolean(g.subgroups?.length))
  const headers = [
    ...(hasGroups ? ["group"] : []),
    ...(hasSubgroups ? ["subgroup"] : []),
    "module",
    "file_path",
    "start_line",
    "priority",
    "issue",
    "suggested_fix",
  ]
  const rows: string[] = [headers.join(",")]

  const pushItem = (f: Data, groupLabel?: string, subgroupLabel?: string) => {
    const cols = [
      ...(hasGroups ? [groupLabel ?? ""] : []),
      ...(hasSubgroups ? [subgroupLabel ?? ""] : []),
      moduleOf(f),
      f.file_path || "",
      f.start_line ?? "",
      f.impact || "compatibility",
      f.message || f.title || "",
      f.suggestion || "",
    ]
    rows.push(cols.map(escapeCsvCell).join(","))
  }

  if (hasGroups) {
    for (const g of opts.grouped) {
      if (g.subgroups && g.subgroups.length > 0) {
        for (const sg of g.subgroups) {
          for (const f of sg.items) pushItem(f, g.label, sg.label)
        }
      } else {
        for (const f of g.items) pushItem(f, g.label)
      }
    }
  } else {
    for (const f of opts.filtered) pushItem(f)
  }

  return rows.join("\r\n")
}

function toJson(opts: FindingsExportOptions, exportedAt: string): string {
  const activeFilters = activeFiltersSummary(opts.query, opts.filters)
  const payload = opts.groupBy && opts.grouped.length > 0
    ? {
        exported_at: exportedAt,
        project: opts.projectName || null,
        total_matching: opts.filtered.length,
        group_by: opts.groupBy,
        filters: activeFilters,
        groups: opts.grouped.map((g) => ({
          key: g.key,
          label: g.label,
          subtitle: g.subtitle || null,
          top_impact: g.topImpact || null,
          count: g.items.length,
          ...(g.subgroups && g.subgroups.length > 0
            ? {
                subgroups: g.subgroups.map((sg) => ({
                  key: sg.key,
                  label: sg.label,
                  top_impact: sg.topImpact || null,
                  count: sg.items.length,
                  findings: sg.items,
                })),
              }
            : { findings: g.items }),
        })),
      }
    : {
        exported_at: exportedAt,
        project: opts.projectName || null,
        total_matching: opts.filtered.length,
        group_by: null,
        filters: activeFilters,
        findings: opts.filtered,
      }
  return JSON.stringify(payload, null, 2)
}

export function exportFindingsFile(opts: FindingsExportOptions): void {
  const exportedAt = new Date().toISOString()
  const stamp = exportedAt.slice(0, 19).replace(/[:T]/g, "-")
  const slug = (opts.projectName || "findings").toLowerCase().replace(/[^a-z0-9_-]+/g, "-")
  const filename = `${slug}-findings-${stamp}.${opts.format}`

  let content = ""
  let mime = "text/plain;charset=utf-8"
  if (opts.format === "md") {
    content = toMarkdown(opts, exportedAt)
    mime = "text/markdown;charset=utf-8"
  } else if (opts.format === "csv") {
    content = toCsv(opts)
    mime = "text/csv;charset=utf-8"
  } else {
    content = toJson(opts, exportedAt)
    mime = "application/json;charset=utf-8"
  }

  const blob = new Blob([content], { type: mime })
  const url = URL.createObjectURL(blob)
  const a = document.createElement("a")
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  a.remove()
  URL.revokeObjectURL(url)
}
