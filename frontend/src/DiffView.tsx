import { useState } from "react"
import { diffWordsWithSpace } from "diff"
import { Tag } from "@carbon/react"
import { type Data } from "./api"

export function diffRows(diff: string) {
  let oldLine = 0,
    newLine = 0
  return diff
    .split("\n")
    .filter((line, index, all) => index < all.length - 1 || line !== "")
    .map((line) => {
      const match = line.match(/^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@/)
      if (match) {
        oldLine = Number(match[1])
        newLine = Number(match[2])
        return { text: line, type: "header", old: "", next: "" }
      }
      if (line.startsWith("---") || line.startsWith("+++"))
        return { text: line, type: "header", old: "", next: "" }
      if (line.startsWith("-"))
        return { text: line, type: "removed", old: String(oldLine++), next: "" }
      if (line.startsWith("+"))
        return { text: line, type: "added", old: "", next: String(newLine++) }
      if (line.startsWith(" "))
        return { text: line, type: "context", old: String(oldLine++), next: String(newLine++) }
      return { text: line, type: "header", old: "", next: "" }
    })
}

function highlight(text: string, other: string | undefined, added: boolean) {
  if (!other) return text
  return diffWordsWithSpace(added ? other : text, added ? text : other)
    .filter((p) => (added ? !p.removed : !p.added))
    .map((part, i) => (
      <span
        key={i}
        className={
          (added ? part.added : part.removed)
            ? added
              ? "diff-highlight-add"
              : "diff-highlight-remove"
            : undefined
        }
      >
        {part.value}
      </span>
    ))
}

export function DiffView({ items }: { items: Data[] }) {
  const [mode, setMode] = useState("unified")

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "1rem" }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: "0.5rem" }}>
        <div style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
          <span style={{ fontSize: "0.8125rem", fontWeight: 600, color: "var(--cds-text-secondary)" }}>
            Proposed changes
          </span>
          <Tag type="blue" size="sm" style={{ margin: 0 }}>
            {items.length} {items.length === 1 ? "file" : "files"}
          </Tag>
        </div>
        <div style={{ maxWidth: "12rem" }}>
          <select
            id="diff-display-select"
            aria-label="Diff display"
            value={mode}
            onChange={(e) => setMode(e.target.value)}
            className="cds--select-input"
            style={{ fontSize: "0.8125rem", height: "2rem" }}
          >
            <option value="unified">Unified diff</option>
            <option value="split">Side-by-side</option>
          </select>
        </div>
      </div>

      {items.map((item) => {
        const rows = diffRows(item.diff)
        const addedCount = rows.filter((r) => r.type === "added").length
        const removedCount = rows.filter((r) => r.type === "removed").length

        const paired: { left?: (typeof rows)[number]; right?: (typeof rows)[number] }[] = []
        for (let i = 0; i < rows.length; i++) {
          const row = rows[i]
          if (row.type === "removed") {
            const removed = []
            while (i < rows.length && rows[i].type === "removed") removed.push(rows[i++])
            const added = []
            while (i < rows.length && rows[i].type === "added") added.push(rows[i++])
            i--
            for (let j = 0; j < Math.max(removed.length, added.length); j++)
              paired.push({ left: removed[j], right: added[j] })
          } else if (row.type === "added") {
            paired.push({ right: row })
          } else {
            paired.push({ left: row, right: row })
          }
        }

        return (
          <div
            key={item.file_path}
            className="panel-card"
            style={{ overflow: "hidden" }}
          >
            {/* File header bar */}
            <div
              className="panel-header"
              style={{
                padding: "0.5rem 0.875rem",
              }}
            >
              <div style={{ display: "flex", alignItems: "center", gap: "0.625rem", minWidth: 0, flexWrap: "wrap" }}>
                <span style={{ fontSize: "0.8125rem", color: "var(--cds-text-secondary)" }}>
                  📄
                </span>
                <span
                  style={{
                    fontFamily: "var(--app-font-mono)",
                    fontSize: "0.8125rem",
                    fontWeight: 600,
                    color: "var(--cds-text-primary)",
                    wordBreak: "break-all",
                  }}
                >
                  {item.file_path}
                </span>
                <div style={{ display: "flex", gap: "0.35rem", fontSize: "0.75rem", fontFamily: "var(--app-font-mono)" }}>
                  {addedCount > 0 && (
                    <span style={{ color: "var(--cds-support-success)", fontWeight: "bold" }}>
                      +{addedCount}
                    </span>
                  )}
                  {removedCount > 0 && (
                    <span style={{ color: "var(--cds-support-error)", fontWeight: "bold" }}>
                      -{removedCount}
                    </span>
                  )}
                </div>
              </div>

              <Tag type="cool-gray" size="sm" style={{ margin: 0 }}>
                {item.original_digest?.slice(0, 12) || "sha256"}
              </Tag>
            </div>

            {/* Diff content */}
            <div style={{ overflowX: "auto" }}>
              <table className="diff-table">
                <tbody>
                  {mode === "unified"
                    ? paired.flatMap((pair, i) => {
                        const entries =
                          pair.left?.type === "context" || pair.left?.type === "header"
                            ? [pair.left]
                            : [pair.left, pair.right].filter(Boolean)
                        return entries.map((row, j) => {
                          if (!row) return null
                          const isHeader = row.type === "header"
                          const isRemoved = row.type === "removed"
                          const isAdded = row.type === "added"

                          const className = isRemoved
                            ? "diff-line-removed"
                            : isAdded
                            ? "diff-line-added"
                            : isHeader
                            ? "diff-line-header"
                            : ""

                          return (
                            <tr key={`${i}-${j}`} className={className}>
                              <td className="diff-gutter">{row.old}</td>
                              <td className="diff-gutter">{row.next}</td>
                              <td
                                style={{
                                  width: "1.5rem",
                                  textAlign: "center",
                                  userSelect: "none",
                                  fontWeight: "bold",
                                  color: isRemoved
                                    ? "var(--cds-support-error)"
                                    : isAdded
                                    ? "var(--cds-support-success)"
                                    : "var(--cds-text-secondary)",
                                }}
                              >
                                {isRemoved ? "-" : isAdded ? "+" : isHeader ? "@@" : " "}
                              </td>
                              <td className="diff-code">
                                {isRemoved || isAdded ? (
                                  highlight(
                                    row.text.slice(1),
                                    (isAdded ? pair.left : pair.right)?.text.slice(1),
                                    isAdded,
                                  )
                                ) : (
                                  row.text
                                )}
                              </td>
                            </tr>
                          )
                        })
                      })
                    : paired.map((pair, i) => (
                        <tr key={i}>
                          {(["left", "right"] as const).map((side) => {
                            const row = pair[side]
                            const other = pair[side === "left" ? "right" : "left"]
                            const isRemoved = row?.type === "removed"
                            const isAdded = row?.type === "added"
                            const isHeader = row?.type === "header"

                            const className = isRemoved
                              ? "diff-line-removed"
                              : isAdded
                              ? "diff-line-added"
                              : isHeader
                              ? "diff-line-header"
                              : ""

                            return (
                              <td
                                key={side}
                                className={className}
                                style={{
                                  verticalAlign: "top",
                                  whiteSpace: "pre",
                                  padding: "0.2rem 0.5rem",
                                  width: "50%",
                                  borderRight: side === "left" ? "1px solid var(--cds-border-subtle-01)" : "none",
                                }}
                              >
                                <span
                                  style={{
                                    color: "var(--cds-text-secondary)",
                                    marginRight: "0.75rem",
                                    display: "inline-block",
                                    width: "2rem",
                                    textAlign: "right",
                                    userSelect: "none",
                                    fontSize: "0.75rem",
                                  }}
                                >
                                  {side === "left" ? row?.old : row?.next}
                                </span>
                                {row && (isRemoved || isAdded ? (
                                  <>
                                    <span
                                      style={{
                                        fontWeight: "bold",
                                        marginRight: "0.35rem",
                                        color: isRemoved ? "var(--cds-support-error)" : "var(--cds-support-success)",
                                      }}
                                    >
                                      {row.text[0]}
                                    </span>
                                    {highlight(row.text.slice(1), other?.text.slice(1), side === "right")}
                                  </>
                                ) : (
                                  row.text
                                ))}
                              </td>
                            )
                          })}
                        </tr>
                      ))}
                </tbody>
              </table>
            </div>

            {/* Footer metadata */}
            <div
              style={{
                padding: "0.375rem 0.875rem",
                backgroundColor: "var(--cds-layer-accent-01)",
                borderTop: "1px solid var(--cds-border-subtle-01)",
                fontSize: "0.75rem",
                color: "var(--cds-text-secondary)",
              }}
            >
              Source fingerprint at preview time:{" "}
              <span style={{ fontFamily: "var(--app-font-mono)", color: "var(--cds-text-primary)" }}>
                {item.original_digest}
              </span>
            </div>
          </div>
        )
      })}
    </div>
  )
}
