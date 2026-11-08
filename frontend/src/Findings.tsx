import { useMemo, useState } from "react"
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
} from "@carbon/react"
import { type Data, pretty } from "./api"
import { Empty, Panel, SelectField, Status, TextField } from "./ui"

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

export function Findings({ report, rules }: { report: Data; rules: Data[] }) {
  const [query, setQuery] = useState("")
  const [filters, setFilters] = useState<Record<string, string>>({})
  const [page, setPage] = useState(0)
  const [selected, setSelected] = useState<Data>()

  const findings: Data[] = report.findings || []
  const moduleName = (f: Data) => f.metadata?.module || f.file_path.split("/")[0]
  const value = (f: Data, key: string) =>
    key === "group" ? findingGroup(f) : key === "module" ? moduleName(f) : f[key]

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
  const rule = rules.find((r) => r.rule_id === selected?.rule_id)

  const hasActiveFilters = Boolean(query || Object.values(filters).some(Boolean))

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "1rem" }}>
      <Panel
        title="Findings"
        badge={
          <Tag type="cool-gray" size="sm" style={{ margin: 0 }}>
            {filtered.length} total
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
              Reset filters
            </Button>
          ) : undefined
        }
      >
        {/* Search & Filter bar */}
        <div style={{ display: "flex", flexDirection: "column", gap: "0.75rem" }}>
          <TextField
            label="Search findings"
            value={query}
            onChange={(v) => {
              setQuery(v)
              setPage(0)
            }}
            help="Filter by rule ID, title, file path, or error message"
          />

          <div
            style={{
              display: "grid",
              gridTemplateColumns: "repeat(auto-fit, minmax(140px, 1fr))",
              gap: "0.75rem",
            }}
          >
            {[
              ["module", "Module"],
              ["file_path", "File"],
              ["rule_id", "Rule"],
              ["group", "Group"],
              ["confidence", "Confidence"],
              ["status", "Status"],
            ].map(([key, label]) => (
              <SelectField
                key={key}
                label={label}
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
        </div>

        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", paddingTop: "0.25rem" }}>
          <span style={{ fontSize: "0.8125rem", color: "var(--cds-text-secondary)" }}>
            Showing <strong style={{ color: "var(--cds-text-primary)" }}>{filtered.length}</strong> findings
            {report.summary?.total_waived ? ` · ${report.summary.total_waived} waived` : ""}
          </span>
          <span style={{ fontSize: "0.75rem", color: "var(--cds-text-secondary)" }}>
            Page {current + 1} of {pages}
          </span>
        </div>

        {!filtered.length ? (
          <Empty title="No matching findings">
            {hasActiveFilters
              ? "Try adjusting your search query or clearing active filters."
              : "No issues detected in the analyzed scope."}
          </Empty>
        ) : (
          <TableContainer style={{ padding: 0 }}>
            <Table size="sm" useZebraStyles>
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
                {filtered.slice(current * limit, (current + 1) * limit).map((f, i) => (
                  <TableRow key={(f.fingerprint || "") + i}>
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
                      <div style={{ fontFamily: "var(--app-font-mono)", fontSize: "0.75rem", color: "var(--cds-text-secondary)", wordBreak: "break-all" }}>
                        {f.file_path}:{f.start_line}
                      </div>
                    </TableCell>
                    <TableCell style={{ verticalAlign: "middle" }}>
                      <div style={{ fontWeight: 600, fontSize: "0.8125rem", color: "var(--cds-text-primary)", marginBottom: "0.25rem" }}>
                        {f.title}
                      </div>
                      <div style={{ display: "flex", gap: "0.5rem", alignItems: "center" }}>
                        <code style={{ fontSize: "0.75rem", padding: "0.1rem 0.35rem", backgroundColor: "var(--cds-layer-accent-01)", borderRadius: "2px" }}>
                          {f.rule_id}
                        </code>
                        {f.status === "waived" && (
                          <Tag type="warm-gray" size="sm" style={{ margin: 0 }}>
                            waived
                          </Tag>
                        )}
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
                        kind="tertiary"
                        onClick={() => setSelected(f)}
                      >
                        Details
                      </Button>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </TableContainer>
        )}

        {/* Pagination bar */}
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", paddingTop: "0.5rem" }}>
          <Button
            size="sm"
            kind="ghost"
            disabled={current === 0}
            onClick={() => setPage(current - 1)}
          >
            Previous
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
            Next
          </Button>
        </div>
      </Panel>

      {/* Detail Modal */}
      <Modal
        open={Boolean(selected)}
        onRequestClose={() => setSelected(undefined)}
        modalHeading={selected?.title || "Finding details"}
        passiveModal
        size="lg"
      >
        <div style={{ display: "flex", flexDirection: "column", gap: "1rem" }}>
          {/* Status strip */}
          <div
            style={{
              display: "flex",
              alignItems: "center",
              gap: "0.75rem",
              padding: "0.625rem 0.875rem",
              backgroundColor: "var(--cds-layer-accent-01)",
              border: "1px solid var(--cds-border-subtle-01)",
              flexWrap: "wrap",
            }}
          >
            <Status value={selected?.impact || ""} />
            <code style={{ fontSize: "0.75rem" }}>{selected?.rule_id}</code>
            <Tag type="cool-gray" size="sm" style={{ margin: 0 }}>
              Confidence: {selected?.confidence || "—"}
            </Tag>
            <Tag type="cool-gray" size="sm" style={{ margin: 0 }}>
              Fix policy: {selected?.fix_policy || "—"}
            </Tag>
            <Tag type="cool-gray" size="sm" style={{ margin: 0 }}>
              Scope: {selected?.scope || "runtime"}
            </Tag>
          </div>

          {/* Location block */}
          <div>
            <div style={{ fontSize: "0.75rem", fontWeight: 600, color: "var(--cds-text-secondary)", marginBottom: "0.25rem" }}>
              Source location
            </div>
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
              {selected?.file_path}:{selected?.start_line}
            </div>
          </div>

          {/* Message */}
          <div>
            <div style={{ fontSize: "0.75rem", fontWeight: 600, color: "var(--cds-text-secondary)", marginBottom: "0.25rem" }}>
              Finding description
            </div>
            <p style={{ margin: 0, fontSize: "0.875rem", lineHeight: 1.5, color: "var(--cds-text-primary)" }}>
              {selected?.message}
            </p>
          </div>

          {/* Recommended Action */}
          <div>
            <h5 style={{ margin: "0 0 0.35rem 0", fontSize: "0.8125rem", fontWeight: 600, color: "var(--cds-text-primary)" }}>
              Recommended action
            </h5>
            <div
              style={{
                padding: "0.75rem",
                backgroundColor: "var(--cds-layer-accent-01)",
                borderLeft: "3px solid var(--cds-interactive-01)",
                fontSize: "0.8125rem",
                color: "var(--cds-text-primary)",
              }}
            >
              {rule?.suggestion || selected?.suggestion || "Review code manually."}
            </div>
          </div>

          {/* Why this rule exists */}
          {(rule?.explanation || selected?.explanation) && (
            <div>
              <h5 style={{ margin: "0 0 0.35rem 0", fontSize: "0.8125rem", fontWeight: 600, color: "var(--cds-text-primary)" }}>
                Why this rule exists
              </h5>
              <p style={{ margin: 0, fontSize: "0.8125rem", color: "var(--cds-text-secondary)", lineHeight: 1.5 }}>
                {rule?.explanation || selected?.explanation}
              </p>
            </div>
          )}

          {/* Evidence */}
          {selected?.evidence && (
            <div>
              <h5 style={{ margin: "0 0 0.35rem 0", fontSize: "0.8125rem", fontWeight: 600, color: "var(--cds-text-primary)" }}>
                Evidence / AST match
              </h5>
              <pre
                style={{
                  margin: 0,
                  padding: "0.75rem",
                  backgroundColor: "var(--cds-layer-accent-01)",
                  border: "1px solid var(--cds-border-subtle-01)",
                  fontFamily: "var(--app-font-mono)",
                  fontSize: "0.75rem",
                  whiteSpace: "pre-wrap",
                  overflowY: "auto",
                  maxHeight: "16rem",
                }}
              >
                {pretty(selected.evidence)}
              </pre>
            </div>
          )}

          {/* Target context */}
          {selected?.target_context && (
            <div>
              <h5 style={{ margin: "0 0 0.35rem 0", fontSize: "0.8125rem", fontWeight: 600, color: "var(--cds-text-primary)" }}>
                Target Odoo context
              </h5>
              <pre
                style={{
                  margin: 0,
                  padding: "0.75rem",
                  backgroundColor: "var(--cds-layer-accent-01)",
                  border: "1px solid var(--cds-border-subtle-01)",
                  fontFamily: "var(--app-font-mono)",
                  fontSize: "0.75rem",
                  whiteSpace: "pre-wrap",
                  overflowY: "auto",
                  maxHeight: "12rem",
                }}
              >
                {pretty(selected.target_context)}
              </pre>
            </div>
          )}
        </div>
      </Modal>
    </div>
  )
}
