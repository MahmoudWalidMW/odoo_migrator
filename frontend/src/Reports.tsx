import { useEffect, useState } from "react"
import { useSearchParams } from "react-router-dom"
import {
  Button,
  Modal,
  Tab,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableHeader,
  TableRow,
  TabList,
  TabPanel,
  TabPanels,
  Tabs,
  Tag,
} from "./ds"
import { api, type Run } from "./api"
import { useApp } from "./context"
import { Empty, PageHeader, Panel, Status } from "./ui"
import { RunView } from "./RunView"
import { Baselines, Runs } from "./ProjectViews"
import { runIdentifier, runOutcome } from "./presentation"

const REPORT_TABS = ["reports", "baselines", "runs"] as const

export function Reports() {
  const { project, runs, rules, error } = useApp()
  const [searchParams, setSearchParams] = useSearchParams()
  const tabParam = searchParams.get("tab") || "reports"
  const normalizedTab = tabParam === "compare" ? "reports" : tabParam
  const activeTabIdx = Math.max(0, REPORT_TABS.indexOf(normalizedTab as (typeof REPORT_TABS)[number]))
  const reports = runs.filter(
    (r) => ["scan", "report"].includes(r.command) && r.state === "completed",
  )
  const latestScan = reports[0]
  const [detail, setDetail] = useState<Run>()
  const [detailModalOpen, setDetailModalOpen] = useState(false)
  const [page, setPage] = useState(0)

  useEffect(() => {
    setDetail(undefined)
    setDetailModalOpen(false)
    setPage(0)
  }, [project.id])

  async function inspectReport(id: string) {
    try {
      const r = await api<Run>("/runs/" + id)
      setDetail(r)
      setDetailModalOpen(true)
    } catch (e) {
      error(e)
    }
  }

  const limit = 10
  const pages = Math.max(1, Math.ceil(reports.length / limit))
  const currentPage = Math.min(page, pages - 1)
  const visibleReports = reports.slice(currentPage * limit, (currentPage + 1) * limit)

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "1rem" }}>
      <PageHeader title="Reports & Ignored Issues" />

      <Tabs
        selectedIndex={activeTabIdx}
        onChange={({ selectedIndex }) => {
          const nextTab = REPORT_TABS[selectedIndex] || "reports"
          setSearchParams(nextTab === "reports" ? {} : { tab: nextTab })
        }}
      >
        <TabList aria-label="Reports and ignored issues" style={{ marginBottom: "1rem" }}>
          <Tab>Reports ({reports.length})</Tab>
          <Tab>Ignored Issues</Tab>
          <Tab>Run History ({runs.length})</Tab>
        </TabList>

        <TabPanels>
          <TabPanel>
            <div style={{ display: "flex", flexDirection: "column", gap: "1rem" }}>
              {latestScan && (
                <Panel
                  title="Latest scan downloads"
                  badge={
                    <Tag type="green" size="sm" style={{ margin: 0, fontFamily: "var(--app-font-mono)" }}>
                      {runIdentifier(latestScan, project.name, runs)}
                    </Tag>
                  }
                >
                  <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap", alignItems: "center" }}>
                    <a
                      href={`/api/v1/runs/${latestScan.id}/executive-export`}
                      target="_blank"
                      rel="noreferrer"
                      className="om--btn om--btn--sm om--btn--primary"
                      style={{ textDecoration: "none" }}
                    >
                      Summary Report (HTML / PDF)
                    </a>
                    {[
                      ["md", "Markdown (.md)"],
                      ["html", "HTML (.html)"],
                      ["csv", "CSV (.csv)"],
                      ["json", "JSON (.json)"],
                    ].map(([fmt, label]) => (
                      <a
                        key={fmt}
                        href={`/api/v1/runs/${latestScan.id}/technical-export?format=${fmt}&download=true`}
                        className="om--btn om--btn--sm om--btn--tertiary"
                        style={{ textDecoration: "none" }}
                      >
                        {label}
                      </a>
                    ))}
                  </div>
                </Panel>
              )}

              <Panel
                title="Saved scan reports"
                badge={
                  <Tag type="cool-gray" size="sm" style={{ margin: 0 }}>
                    {reports.length} available
                  </Tag>
                }
              >
                {reports.length ? (
                  <>
                    <TableContainer style={{ padding: 0 }}>
                      <Table size="sm">
                        <TableHead>
                          <TableRow>
                            <TableHeader>Report</TableHeader>
                            <TableHeader>Created</TableHeader>
                            <TableHeader>Outcome</TableHeader>
                            <TableHeader style={{ textAlign: "right" }}>Actions</TableHeader>
                          </TableRow>
                        </TableHead>
                        <TableBody>
                          {visibleReports.map((r) => (
                            <TableRow key={r.id}>
                              <TableCell style={{ verticalAlign: "middle" }}>
                                <div style={{ display: "flex", alignItems: "center", gap: "0.5rem", flexWrap: "wrap" }}>
                                  <span style={{ fontFamily: "var(--app-font-mono)", fontSize: "0.8125rem", fontWeight: 600 }}>
                                    {runIdentifier(r, project.name, runs)}
                                  </span>
                                  <Tag type="cool-gray" size="sm" style={{ margin: 0, fontFamily: "var(--app-font-mono)" }}>
                                    {r.command}
                                  </Tag>
                                </div>
                              </TableCell>
                              <TableCell style={{ verticalAlign: "middle", fontSize: "0.75rem", color: "var(--om-text-secondary)" }}>
                                {new Date(r.created_at).toLocaleString()}
                              </TableCell>
                              <TableCell style={{ verticalAlign: "middle" }}>
                                <Status value={runOutcome(r).label} />
                              </TableCell>
                              <TableCell style={{ verticalAlign: "middle", textAlign: "right" }}>
                                <div style={{ display: "flex", justifyContent: "flex-end", gap: "0.25rem", flexWrap: "wrap" }}>
                                  <a
                                    href={`/api/v1/runs/${r.id}/executive-export`}
                                    target="_blank"
                                    rel="noreferrer"
                                    className="om--btn om--btn--sm om--btn--ghost"
                                    style={{ textDecoration: "none" }}
                                  >
                                    HTML / PDF
                                  </a>
                                  <Button
                                    size="sm"
                                    kind="tertiary"
                                    onClick={() => void inspectReport(r.id)}
                                  >
                                    Inspect
                                  </Button>
                                </div>
                              </TableCell>
                            </TableRow>
                          ))}
                        </TableBody>
                      </Table>
                    </TableContainer>

                    {pages > 1 && (
                      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", paddingTop: "0.25rem" }}>
                        <Button size="sm" kind="ghost" disabled={currentPage === 0} onClick={() => setPage(currentPage - 1)}>
                          ← Previous
                        </Button>
                        <span style={{ fontSize: "0.75rem", color: "var(--om-text-secondary)", fontVariantNumeric: "tabular-nums" }}>
                          Page {currentPage + 1} of {pages}
                        </span>
                        <Button size="sm" kind="ghost" disabled={currentPage + 1 >= pages} onClick={() => setPage(currentPage + 1)}>
                          Next →
                        </Button>
                      </div>
                    )}
                  </>
                ) : (
                  <Empty title="No scan reports yet">
                    Run a scan first to generate Summary and Technical migration reports.
                  </Empty>
                )}
              </Panel>

              <Modal
                open={detailModalOpen && Boolean(detail)}
                onRequestClose={() => setDetailModalOpen(false)}
                modalHeading={detail ? `Report details — ${runIdentifier(detail, project.name, runs)}` : "Report details"}
                passiveModal
                size="lg"
              >
                {detail && <RunView run={detail} rules={rules} />}
              </Modal>
            </div>
          </TabPanel>

          <TabPanel>
            <Baselines embedded />
          </TabPanel>

          <TabPanel>
            <Runs embedded />
          </TabPanel>
        </TabPanels>
      </Tabs>
    </div>
  )
}
