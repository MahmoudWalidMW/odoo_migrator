import { type ReactNode } from "react"
import { type Data } from "./api"

export type SourceLine = { line: number; text: string }
export type SourceSnippet = {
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

export function extractHighlightTokens(f: Data): string[] {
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

export function renderHighlightedLine(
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

export function extractKeyFacts(f: Data, tokens: string[]): Array<{ label: string; value: string; accent?: boolean }> {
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

