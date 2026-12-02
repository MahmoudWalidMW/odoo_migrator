import { useEffect, useState } from "react"
import { Link } from "react-router-dom"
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
import { api, type Data, type Run } from "./api"
import { useApp } from "./context"
import { DataTable, Empty, PageHeader, Panel, PathField, SelectField, Status } from "./ui"
import { Operation } from "./Operations"
import { RunView } from "./RunView"
import { runIdentifier, runOutcome } from "./presentation"

export function RunList({
  runs,
  onSelect,
}: {
  runs: Run[]
  onSelect?: (r: Run) => void
}) {
  const { project, runs: allRuns, refresh, error } = useApp()

  return (
    <TableContainer style={{ padding: 0 }}>
      <Table size="sm">
        <TableHead>
          <TableRow>
            {["Operation", "Started", "Status", "Exit", ""].map((s) => (
              <TableHeader key={s} style={{ fontSize: "0.75rem", textTransform: "none" }}>
                {s}
              </TableHeader>
            ))}
          </TableRow>
        </TableHead>
        <TableBody>
          {runs.map((r) => (
            <TableRow key={r.id}>
              <TableCell style={{ verticalAlign: "middle" }}>
                <div style={{ display: "flex", alignItems: "center", gap: "0.5rem", flexWrap: "wrap" }}>
                  <span style={{ fontSize: "0.8125rem", fontWeight: 600, fontFamily: "var(--app-font-mono)", color: "var(--om-text-primary)" }}>
                    {r.command}
                  </span>
                  <Tag type="cool-gray" size="sm" style={{ margin: 0, fontFamily: "var(--app-font-mono)" }}>
                    {runIdentifier(r, project.name, allRuns)}
                  </Tag>
                </div>
              </TableCell>
              <TableCell style={{ verticalAlign: "middle", fontSize: "0.75rem", color: "var(--om-text-secondary)" }}>
                {new Date(r.created_at).toLocaleString()}
              </TableCell>
              <TableCell style={{ verticalAlign: "middle" }}>
                <Status value={runOutcome(r).label} />
              </TableCell>
              <TableCell style={{ verticalAlign: "middle", fontSize: "0.75rem", fontFamily: "var(--app-font-mono)", color: "var(--om-text-secondary)" }}>
                {r.exit_code !== undefined ? `exit ${r.exit_code}` : "—"}
              </TableCell>
              <TableCell style={{ verticalAlign: "middle", textAlign: "right" }}>
                <div style={{ display: "flex", justifyContent: "flex-end", gap: "0.25rem" }}>
                  {onSelect ? (
                    <Button size="sm" kind="ghost" onClick={() => onSelect(r)}>
                      View
                    </Button>
                  ) : (
                    <Link to="/runs" className="om--btn om--btn--sm om--btn--ghost" style={{ textDecoration: "none" }}>
                      View runs
                    </Link>
                  )}
                  {r.state === "queued" && (
                    <Button
                      size="sm"
                      kind="danger--ghost"
                      onClick={() =>
                        void api("/runs/" + r.id, undefined, "DELETE")
                          .then(refresh)
                          .catch(error)
                      }
                    >
                      Cancel
                    </Button>
                  )}
                </div>
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </TableContainer>
  )
}

export function Runs({ embedded = false }: { embedded?: boolean }) {
  const { runs, rules, error, project } = useApp()
  const [selected, setSelected] = useState("")
  const [detail, setDetail] = useState<Run>()
  const [modalOpen, setModalOpen] = useState(false)
  const state = runs.find((r) => r.id === selected)?.state

  useEffect(() => {
    setSelected("")
    setDetail(undefined)
    setModalOpen(false)
  }, [project.id])

  useEffect(() => {
    if (!selected) return
    const load = () =>
      api<Run>("/runs/" + selected)
        .then((r) => {
          setDetail(r)
          setModalOpen(true)
        })
        .catch(error)
    void load()
    const t = setInterval(() => {
      if (["queued", "running"].includes(state || "")) void load()
    }, 1000)
    return () => clearInterval(t)
  }, [selected, state, error])

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "0.875rem" }}>
      {!embedded && <PageHeader title="Operation History" />}
      <Panel
        title="Recorded runs"
        badge={
          <Tag type="cool-gray" size="sm" style={{ margin: 0 }}>
            {runs.length} runs
          </Tag>
        }
      >
        {runs.length ? (
          <RunList
            runs={runs}
            onSelect={(r) => {
              setSelected(r.id)
              setModalOpen(true)
            }}
          />
        ) : (
          <Empty title="No operations recorded">No operations yet.</Empty>
        )}
      </Panel>

      {/* Focused Modal Dialog so user NEVER has to scroll down to view run details! */}
      <Modal
        open={modalOpen && Boolean(detail)}
        onRequestClose={() => {
          setModalOpen(false)
          setSelected("")
        }}
        modalHeading={detail ? `${runIdentifier(detail, project.name, runs)} · ${detail.command} execution details` : "Execution details"}
        passiveModal
        size="lg"
      >
        {detail && <RunView run={detail} rules={rules} />}
      </Modal>
    </div>
  )
}

export function Environment({ embedded = false }: { embedded?: boolean }) {
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "0.875rem" }}>
      {!embedded && <PageHeader title="Environment & Diagnostics" />}
      <Tabs>
        <TabList aria-label="Environment tools" style={{ marginBottom: "0.875rem" }}>
          <Tab>Doctor</Tab>
          <Tab>Target Index</Tab>
          <Tab>Rule Reference</Tab>
        </TabList>
        <TabPanels>
          <TabPanel>
            <Operation command="doctor" />
          </TabPanel>
          <TabPanel>
            <Operation command="index" />
          </TabPanel>
          <TabPanel>
            <Operation command="explain" />
          </TabPanel>
        </TabPanels>
      </Tabs>
    </div>
  )
}

export function Baselines({ embedded = false }: { embedded?: boolean }) {
  const { project, error } = useApp()
  const defaultPath = project.root
    ? `${project.root.replace(/\/+$/, "")}/.odoo-migrator/baseline.json`
    : ".odoo-migrator/baseline.json"
  const [path, setPath] = useState(defaultPath)
  const [baseline, setBaseline] = useState<Data>()
  const [pickerOpen, setPickerOpen] = useState(false)
  const [generateOpen, setGenerateOpen] = useState(false)

  useEffect(() => {
    setPath(defaultPath)
    setBaseline(undefined)
    void api(`/projects/${project.id}/baseline?path=${encodeURIComponent(defaultPath)}`)
      .then(setBaseline)
      .catch(() => setBaseline(undefined))
  }, [project.id, defaultPath])

  const entries = baseline?.entries || []

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "1rem" }}>
      {!embedded && (
        <PageHeader
          title="Ignored Issues"
          actions={
            <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
              <Button size="sm" kind="tertiary" onClick={() => setGenerateOpen(true)}>
                Create ignore list
              </Button>
              <Link to="/scan" className="om--btn om--btn--sm om--btn--primary" style={{ textDecoration: "none" }}>
                Use in scan →
              </Link>
            </div>
          }
        />
      )}

      <Panel
        title="Ignored issues list"
        subtitle=".odoo-migrator/baseline.json"
        badge={
          <Tag type="cool-gray" size="sm" style={{ margin: 0 }}>
            {entries.length} {entries.length === 1 ? "ignored issue" : "ignored issues"}
          </Tag>
        }
        actions={
          <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
            {embedded && (
              <Button size="sm" kind="tertiary" onClick={() => setGenerateOpen(true)}>
                Create ignore list
              </Button>
            )}
            <Button
              size="sm"
              kind={pickerOpen ? "secondary" : "ghost"}
              onClick={() => setPickerOpen((o) => !o)}
            >
              {pickerOpen ? "Close file picker" : "Open another file"}
            </Button>
          </div>
        }
      >
        {pickerOpen && (
          <div
            style={{
              display: "flex",
              gap: "0.75rem",
              alignItems: "flex-end",
              flexWrap: "wrap",
              padding: "0.75rem",
              background: "var(--om-layer-02)",
              border: "1px solid var(--om-border-subtle-01)",
              borderRadius: "6px",
            }}
          >
            <div style={{ flex: "1 1 20rem", minWidth: 0 }}>
              <PathField
                pid={project.id}
                label="Baseline path"
                value={path}
                onChange={setPath}
              />
            </div>
            <Button
              size="md"
              kind="primary"
              disabled={!path}
              onClick={() =>
                void api(`/projects/${project.id}/baseline?path=${encodeURIComponent(path)}`)
                  .then((res) => {
                    setBaseline(res)
                    setPickerOpen(false)
                  })
                  .catch(error)
              }
            >
              Open ignore list
            </Button>
          </div>
        )}

        {baseline ? (
          entries.length ? (
            <DataTable
              rows={entries}
              columns={[
                ["rule_id", "Rule"],
                ["file_path", "File"],
                ["reason", "Note"],
              ]}
            />
          ) : (
            <Empty title="No ignored issues" compact>
              This ignore list contains 0 entries.
            </Empty>
          )
        ) : (
          <Empty
            title="No ignored issues saved yet"
            action={
              <Link to="/scan" className="om--btn om--btn--sm om--btn--tertiary" style={{ textDecoration: "none" }}>
                Ignore issues from Scan
              </Link>
            }
          >
            Ignore individual issues from any Scan finding drawer, or create an ignore list from current scan issues using the button above.
          </Empty>
        )}
      </Panel>

      <Modal
        open={generateOpen}
        onRequestClose={() => setGenerateOpen(false)}
        modalHeading="Create ignore list from scan"
        passiveModal
        size="lg"
      >
        <Operation command="baseline" />
      </Modal>
    </div>
  )
}
