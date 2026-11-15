import { useEffect, useState } from "react"
import { Button, Modal, Tab, TabList, TabPanel, TabPanels, Tabs, Tag } from "@carbon/react"
import { api, type Data, type Run } from "./api"
import { useApp } from "./context"
import { Empty, PageHeader, Panel, PathField, SelectField, StatTile } from "./ui"
import { RunView } from "./RunView"
import { Findings } from "./Findings"
import { formatRunLabel, runIdentifier } from "./presentation"

export function Reports() {
  const { project, runs, rules, error, refresh } = useApp()
  const reports = runs.filter(
    (r) => ["scan", "report"].includes(r.command) && r.state === "completed",
  )
  const [path, setPath] = useState("")
  const [selected, setSelected] = useState("")
  const [detail, setDetail] = useState<Run>()
  const [detailModalOpen, setDetailModalOpen] = useState(false)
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
    if (selected) {
      void api<Run>("/runs/" + selected)
        .then((r) => {
          setDetail(r)
          setDetailModalOpen(true)
        })
        .catch(error)
      }
  }, [selected])

  const options: [string, string][] = [
    ["", "Select a report"],
    ...reports.map(
      (r) =>
        [r.id, formatRunLabel(r, project.name, r.command, runs)] as [string, string],
    ),
  ]

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "0.875rem" }}>
      <PageHeader
        title="Reports & Comparisons"
        subtitle="Inspect previous execution reports, import external JSON summaries, or compare before-and-after scan deltas."
      />

      {/* Saved Reports / Import */}
      <Panel
        title="Saved reports"
        badge={
          <Tag type="cool-gray" size="sm" style={{ margin: 0 }}>
            {reports.length} available
          </Tag>
        }
      >
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fit, minmax(280px, 1fr))",
            gap: "0.75rem",
            alignItems: "start",
          }}
        >
          <div>
            <PathField
              pid={project.id}
              label="Import JSON report"
              value={path}
              onChange={setPath}
            />
            <div style={{ marginTop: "0.35rem" }}>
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
            gridTemplateColumns: "repeat(auto-fit, minmax(260px, 1fr))",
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
                <div style={{ fontSize: "0.75rem", color: "var(--cds-text-secondary)", marginBottom: "0.35rem" }}>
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
                <div className="stat-grid" style={{ marginBottom: "0.75rem" }}>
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

                {/* Categorized Tabs instead of endless vertical stacking */}
                <Tabs>
                  <TabList aria-label="Comparison categories" style={{ marginBottom: "0.75rem" }}>
                    <Tab>Resolved ({comparison.resolved?.length ?? 0})</Tab>
                    <Tab>Persistent ({comparison.persistent?.length ?? 0})</Tab>
                    <Tab>New ({comparison.new?.length ?? 0})</Tab>
                    {Boolean(comparison.waiver_changes?.length) && (
                      <Tab>Waivers ({comparison.waiver_changes.length})</Tab>
                    )}
                  </TabList>

                  <TabPanels>
                    <TabPanel>
                      <h4 style={{ margin: "0 0 0.5rem 0", fontSize: "0.9375rem", fontWeight: 600 }}>
                        Resolved
                      </h4>
                      <Findings report={{ findings: comparison.resolved }} rules={rules} />
                    </TabPanel>

                    <TabPanel>
                      <h4 style={{ margin: "0 0 0.5rem 0", fontSize: "0.9375rem", fontWeight: 600 }}>
                        Persistent
                      </h4>
                      <Findings report={{ findings: comparison.persistent }} rules={rules} />
                    </TabPanel>

                    <TabPanel>
                      <h4 style={{ margin: "0 0 0.5rem 0", fontSize: "0.9375rem", fontWeight: 600 }}>
                        New
                      </h4>
                      <Findings report={{ findings: comparison.new }} rules={rules} />
                    </TabPanel>

                    {Boolean(comparison.waiver_changes?.length) && (
                      <TabPanel>
                        <h4 style={{ margin: "0 0 0.5rem 0", fontSize: "0.9375rem", fontWeight: 600 }}>
                          Waiver changes
                        </h4>
                        <div style={{ display: "flex", flexDirection: "column", gap: "0.35rem" }}>
                          {comparison.waiver_changes.map((x: Data) => (
                            <div
                              key={x.after.fingerprint}
                              style={{
                                display: "flex",
                                justifyContent: "space-between",
                                padding: "0.5rem 0.75rem",
                                backgroundColor: "var(--cds-layer-accent-01)",
                                border: "1px solid var(--cds-border-subtle-01)",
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
                      </TabPanel>
                    )}
                  </TabPanels>
                </Tabs>
              </div>
            )}
          </div>
        )}
      </Panel>

      {/* Report Details in a focused Modal Dialog so user doesn't scroll */}
      <Modal
        open={detailModalOpen && Boolean(detail)}
        onRequestClose={() => setDetailModalOpen(false)}
        modalHeading={detail ? `Report details — ${runIdentifier(detail, project.name, runs)}` : "Report details"}
        passiveModal
        size="lg"
      >
        {detail && <RunView run={detail} rules={rules} />}
      </Modal>

      {!reports.length && !comparison && (
        <Empty title="No reports saved yet">
          Start a migration scan or import an existing CLI report to begin.
        </Empty>
      )}
    </div>
  )
}
