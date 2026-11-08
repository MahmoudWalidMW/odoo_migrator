import { useEffect, useState } from "react"
import { Button, Tag } from "@carbon/react"
import { api, type Data, type Run } from "./api"
import { useApp } from "./context"
import { Empty, Panel, PathField, SelectField, StatTile } from "./ui"
import { RunView } from "./RunView"
import { Findings } from "./Findings"

export function Reports() {
  const { project, runs, rules, error, refresh } = useApp()
  const reports = runs.filter(
    (r) => ["scan", "report"].includes(r.command) && r.state === "completed",
  )
  const [path, setPath] = useState("")
  const [selected, setSelected] = useState("")
  const [detail, setDetail] = useState<Run>()
  const [before, setBefore] = useState("")
  const [after, setAfter] = useState("")
  const [comparison, setComparison] = useState<Data>()

  useEffect(() => {
    setSelected("")
    setDetail(undefined)
    setBefore("")
    setAfter("")
    setComparison(undefined)
  }, [project.id])

  useEffect(() => {
    if (selected) void api<Run>("/runs/" + selected).then(setDetail).catch(error)
  }, [selected])

  const options: [string, string][] = [
    ["", "Select a report"],
    ...reports.map(
      (r) =>
        [r.id, new Date(r.created_at).toLocaleString() + " · " + r.command] as [string, string],
    ),
  ]

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "1rem" }}>
      {/* Saved Reports / Import */}
      <Panel
        title="Saved reports"
        badge={
          <Tag type="cool-gray" size="sm" style={{ margin: 0 }}>
            {reports.length} available
          </Tag>
        }
      >
        <span style={{ fontSize: "0.8125rem", color: "var(--cds-text-secondary)" }}>
          Every scan and report run is archived. You can also import standalone JSON reports generated
          via the CLI to audit them in the web interface.
        </span>

        <div
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fit, minmax(280px, 1fr))",
            gap: "0.75rem",
            alignItems: "end",
          }}
        >
          <div>
            <PathField
              pid={project.id}
              label="Import JSON report"
              value={path}
              onChange={setPath}
            />
            <div style={{ marginTop: "0.5rem" }}>
              <Button
                size="sm"
                kind="tertiary"
                disabled={!path}
                onClick={() =>
                  void api(`/projects/${project.id}/reports/import`, { path })
                    .then(async (r) => {
                      await refresh()
                      setSelected(r.id)
                    })
                    .catch(error)
                }
              >
                Import report
              </Button>
            </div>
          </div>

          <div>
            <SelectField
              label="Report"
              value={selected}
              onChange={setSelected}
              options={options}
            />
          </div>
        </div>
      </Panel>

      {/* Compare Scans */}
      <Panel
        title="Compare Scans"
        subtitle="Diff findings between two executions"
      >
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fit, minmax(280px, 1fr))",
            gap: "0.75rem",
          }}
        >
          <SelectField
            label="Before"
            value={before}
            onChange={(v) => {
              setBefore(v)
              setComparison(undefined)
            }}
            options={options}
          />
          <SelectField
            label="After"
            value={after}
            onChange={(v) => {
              setAfter(v)
              setComparison(undefined)
            }}
            options={options}
          />
        </div>

        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", paddingTop: "0.25rem" }}>
          <Button
            size="md"
            kind="primary"
            disabled={!before || !after || before === after}
            onClick={() =>
              void api(`/projects/${project.id}/compare?before=${before}&after=${after}`)
                .then(setComparison)
                .catch(error)
            }
          >
            Compare reports
          </Button>
          {before && after && before === after && (
            <span style={{ fontSize: "0.75rem", color: "var(--cds-support-warning)" }}>
              Please choose two distinct reports to compare.
            </span>
          )}
        </div>

        {comparison && (
          <div style={{ paddingTop: "0.5rem" }}>
            {!comparison.compatible ? (
              <div
                style={{
                  padding: "0.75rem",
                  backgroundColor: "var(--cds-layer-accent-01)",
                  borderLeft: "3px solid var(--cds-support-warning)",
                }}
              >
                <div style={{ fontSize: "0.8125rem", fontWeight: 600, color: "var(--cds-support-warning)", marginBottom: "0.25rem" }}>
                  Incompatible comparison
                </div>
                <div style={{ fontSize: "0.8125rem", color: "var(--cds-text-primary)", marginBottom: "0.5rem" }}>
                  These reports cannot establish which findings were resolved:
                </div>
                <div style={{ display: "flex", flexDirection: "column", gap: "0.25rem" }}>
                  {comparison.reasons?.map((r: string) => (
                    <span key={r} style={{ fontSize: "0.75rem", fontFamily: "var(--app-font-mono)", color: "var(--cds-text-secondary)" }}>
                      • {r}
                    </span>
                  ))}
                </div>
              </div>
            ) : (
              <div>
                <div style={{ fontSize: "0.75rem", fontWeight: 600, color: "var(--cds-text-secondary)", marginBottom: "0.5rem" }}>
                  Comparison summary
                </div>
                <div className="stat-grid">
                  <StatTile
                    label="Resolved findings"
                    value={comparison.resolved?.length ?? 0}
                    status="success"
                  />
                  <StatTile
                    label="Persistent findings"
                    value={comparison.persistent?.length ?? 0}
                    status="neutral"
                  />
                  <StatTile
                    label="New findings"
                    value={comparison.new?.length ?? 0}
                    status={comparison.new?.length > 0 ? "danger" : "neutral"}
                  />
                  <StatTile
                    label="Waiver changes"
                    value={comparison.waiver_changes?.length ?? 0}
                    status="warning"
                  />
                </div>
              </div>
            )}
          </div>
        )}
      </Panel>

      {/* Comparison Sections */}
      {comparison?.compatible && (
        <div style={{ display: "flex", flexDirection: "column", gap: "1rem" }}>
          <Panel
            title="Resolved"
            badge={
              <Tag type="green" size="sm" style={{ margin: 0 }}>
                {comparison.resolved.length} resolved
              </Tag>
            }
          >
            <Findings report={{ findings: comparison.resolved }} rules={rules} />
          </Panel>

          <Panel
            title="Persistent"
            badge={
              <Tag type="cool-gray" size="sm" style={{ margin: 0 }}>
                {comparison.persistent.length} persistent
              </Tag>
            }
          >
            <Findings report={{ findings: comparison.persistent }} rules={rules} />
          </Panel>

          <Panel
            title="New"
            badge={
              <Tag
                type={comparison.new.length > 0 ? "red" : "cool-gray"}
                size="sm"
                style={{ margin: 0 }}
              >
                {comparison.new.length} new
              </Tag>
            }
          >
            <Findings report={{ findings: comparison.new }} rules={rules} />
          </Panel>

          {comparison.waiver_changes?.length > 0 && (
            <Panel title="Waiver changes">
              <div style={{ display: "flex", flexDirection: "column", gap: "0.35rem" }}>
                {comparison.waiver_changes.map((x: Data) => (
                  <div
                    key={x.after.fingerprint}
                    style={{
                      display: "flex",
                      justifyContent: "space-between",
                      padding: "0.5rem",
                      backgroundColor: "var(--cds-layer-accent-01)",
                      fontSize: "0.8125rem",
                      fontFamily: "var(--app-font-mono)",
                    }}
                  >
                    <span style={{ color: "var(--cds-text-primary)" }}>
                      {x.after.file_path} · <code style={{ fontSize: "0.75rem" }}>{x.after.rule_id}</code>
                    </span>
                    <Tag type="cool-gray" size="sm" style={{ margin: 0 }}>
                      {x.before.status} → {x.after.status}
                    </Tag>
                  </div>
                ))}
              </div>
            </Panel>
          )}
        </div>
      )}

      {/* Detail Run Viewer or Empty */}
      {detail ? (
        <RunView run={detail} rules={rules} />
      ) : (
        !reports.length && (
          <Empty title="No reports saved yet">
            Start a migration scan or import an existing CLI report to begin.
          </Empty>
        )
      )}
    </div>
  )
}
