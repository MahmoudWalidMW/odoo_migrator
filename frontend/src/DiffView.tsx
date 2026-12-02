import { useState } from "react"
import { diffWordsWithSpace } from "diff"
import { Button, Tag } from "./ds"
import { type Data } from "./api"
import { SelectField } from "./ui"

function shortFilePath(p: string) {
  const parts = p.replaceAll("\\", "/").split("/").filter(Boolean)
  return parts.length <= 3 ? p : parts.slice(-3).join("/")
}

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
      if (line.startsWith("--- ") || line.startsWith("+++ ")) {
        const prefix = line.slice(0, 4)
        const rest = line.slice(4).replace(/^[ab]\//, "")
        return { text: `${prefix}${shortFilePath(rest)}`, type: "header", old: "", next: "" }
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
  const [mode, setMode] = useState(() => {
    try {
      return localStorage.getItem("migrator-diff-mode") || "unified"
    } catch {
      return "unified"
    }
  })
  const [selectedIndex, setSelectedIndex] = useState(0)

  const updateMode = (next: string) => {
    setMode(next)
    try {
      localStorage.setItem("migrator-diff-mode", next)
    } catch {}
  }

  if (!items.length) {
    return null
  }

  const activeIndex = Math.min(selectedIndex, items.length - 1)
  const currentItem = items[activeIndex] || items[0]

  const renderDiffTable = (item: Data) => {
    const rows = diffRows(item.diff)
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
      <div style={{ overflowX: "auto", maxHeight: "36rem", overflowY: "auto" }}>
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
                            width: "1.25rem",
                            textAlign: "center",
                            userSelect: "none",
                            fontWeight: 600,
                            color: isRemoved
                              ? "var(--om-support-error)"
                              : isAdded
                              ? "var(--om-support-success)"
                              : "var(--om-text-secondary)",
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
                            padding: "0.15rem 0.4rem",
                            width: "50%",
                            borderRight: side === "left" ? "1px solid var(--om-border-subtle-01)" : "none",
                          }}
                        >
                          <span
                            style={{
                              color: "var(--om-text-secondary)",
                              marginRight: "0.5rem",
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
                                  fontWeight: 600,
                                  marginRight: "0.25rem",
                                  color: isRemoved ? "var(--om-support-error)" : "var(--om-support-success)",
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
    )
  }

  const activeRows = diffRows(currentItem.diff)
  const activeAdded = activeRows.filter((r) => r.type === "added").length
  const activeRemoved = activeRows.filter((r) => r.type === "removed").length

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "0.75rem" }}>
      {/* Top Bar with Mode Selector & File Count */}
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: "0.5rem" }}>
        <div style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
          <span style={{ fontSize: "0.875rem", fontWeight: 600, color: "var(--om-text-primary)" }}>
            Proposed changes
          </span>
          <Tag type="blue" size="sm" style={{ margin: 0 }}>
            {items.length} {items.length === 1 ? "file" : "files"}
          </Tag>
        </div>

        <div style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
          {items.length > 1 && (
            <div style={{ display: "flex", gap: "0.25rem" }}>
              <Button
                size="sm"
                kind="ghost"
                disabled={activeIndex === 0}
                onClick={() => setSelectedIndex((i) => Math.max(0, i - 1))}
              >
                ← Prev
              </Button>
              <Button
                size="sm"
                kind="ghost"
                disabled={activeIndex >= items.length - 1}
                onClick={() => setSelectedIndex((i) => Math.min(items.length - 1, i + 1))}
              >
                Next →
              </Button>
            </div>
          )}
          <div style={{ width: "9.5rem" }}>
            <SelectField
              id="diff-display-select"
              label="Diff display"
              hideLabel
              size="sm"
              value={mode}
              onChange={updateMode}
              options={[
                ["unified", "Unified diff"],
                ["split", "Side-by-side"],
              ]}
            />
          </div>
        </div>
      </div>

      {/* Main Diff Content: Master-Detail if multiple files, single panel if 1 file */}
      {items.length > 1 ? (
        <div className="diff-layout">
          {/* File Selector Sidebar */}
          <div className="diff-file-list">
            <div
              style={{
                padding: "0.5rem 0.75rem",
                borderBottom: "1px solid var(--om-border-subtle-01)",
                backgroundColor: "var(--om-layer-02)",
                fontSize: "0.75rem",
                fontWeight: 600,
                color: "var(--om-text-secondary)",
              }}
            >
              Changed files ({items.length})
            </div>
            {items.map((item, idx) => {
              const rows = diffRows(item.diff)
              const add = rows.filter((r) => r.type === "added").length
              const rem = rows.filter((r) => r.type === "removed").length
              const isActive = idx === activeIndex

              return (
                <button
                  key={item.file_path}
                  type="button"
                  className={`diff-file-item ${isActive ? "is-active" : ""}`}
                  onClick={() => setSelectedIndex(idx)}
                >
                  <span
                    style={{
                      overflow: "hidden",
                      textOverflow: "ellipsis",
                      whiteSpace: "nowrap",
                      marginRight: "0.5rem",
                      color: isActive ? "var(--om-text-primary)" : "var(--om-text-secondary)",
                    }}
                    title={item.file_path}
                  >
                    {shortFilePath(item.file_path)}
                  </span>
                  <div style={{ display: "flex", gap: "0.25rem", flexShrink: 0, fontSize: "0.6875rem" }}>
                    {add > 0 && <span style={{ color: "var(--om-support-success)", fontWeight: "bold" }}>+{add}</span>}
                    {rem > 0 && <span style={{ color: "var(--om-support-error)", fontWeight: "bold" }}>-{rem}</span>}
                  </div>
                </button>
              )
            })}
          </div>

          {/* Focused Diff Pane */}
          <div className="diff-detail-pane panel-card" style={{ overflow: "hidden" }}>
            <div className="panel-header" style={{ padding: "0.5rem 0.75rem" }}>
              <div style={{ display: "flex", alignItems: "center", gap: "0.5rem", minWidth: 0 }}>
                <span
                  style={{
                    fontFamily: "var(--app-font-mono)",
                    fontSize: "0.8125rem",
                    fontWeight: 600,
                    color: "var(--om-text-primary)",
                    wordBreak: "break-all",
                  }}
                  title={currentItem.file_path}
                >
                  {shortFilePath(currentItem.file_path)}
                </span>
                <div style={{ display: "flex", gap: "0.25rem", fontSize: "0.75rem", fontFamily: "var(--app-font-mono)" }}>
                  {activeAdded > 0 && (
                    <span style={{ color: "var(--om-support-success)", fontWeight: "bold" }}>
                      +{activeAdded}
                    </span>
                  )}
                  {activeRemoved > 0 && (
                    <span style={{ color: "var(--om-support-error)", fontWeight: "bold" }}>
                      -{activeRemoved}
                    </span>
                  )}
                </div>
              </div>

              <Tag type="cool-gray" size="sm" style={{ margin: 0 }}>
                {currentItem.original_digest?.slice(0, 12) || "sha256"}
              </Tag>
            </div>

            {renderDiffTable(currentItem)}
          </div>
        </div>
      ) : (
        /* Single File View */
        <div className="panel-card" style={{ overflow: "hidden" }}>
          <div className="panel-header" style={{ padding: "0.5rem 0.75rem" }}>
            <div style={{ display: "flex", alignItems: "center", gap: "0.5rem", minWidth: 0 }}>
              <span
                style={{
                  fontFamily: "var(--app-font-mono)",
                  fontSize: "0.8125rem",
                  fontWeight: 600,
                  color: "var(--om-text-primary)",
                  wordBreak: "break-all",
                }}
                title={currentItem.file_path}
              >
                {shortFilePath(currentItem.file_path)}
              </span>
              <div style={{ display: "flex", gap: "0.25rem", fontSize: "0.75rem", fontFamily: "var(--app-font-mono)" }}>
                {activeAdded > 0 && (
                  <span style={{ color: "var(--om-support-success)", fontWeight: "bold" }}>
                    +{activeAdded}
                  </span>
                )}
                {activeRemoved > 0 && (
                  <span style={{ color: "var(--om-support-error)", fontWeight: "bold" }}>
                    -{activeRemoved}
                  </span>
                )}
              </div>
            </div>

            <Tag type="cool-gray" size="sm" style={{ margin: 0 }}>
              {currentItem.original_digest?.slice(0, 12) || "sha256"}
            </Tag>
          </div>

          {renderDiffTable(currentItem)}
        </div>
      )}
    </div>
  )
}
