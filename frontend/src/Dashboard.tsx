import { useEffect, useState } from "react"
import { Link, useNavigate } from "react-router-dom"
import { Modal } from "./ds"
import { api, type Data, type Run } from "./api"
import { useApp } from "./context"
import { ActionBanner, Empty, PageHeader, Panel, SectionHeader, StatTile } from "./ui"
import { RunList } from "./ProjectViews"
import { RunView } from "./RunView"
import { runIdentifier } from "./presentation"

export function Dashboard() {
  const { runs, rules, error, project } = useApp()
  const navigate = useNavigate()
  const scan = runs.find((r) => r.command === "scan" && ["completed", "failed"].includes(r.state))
  const fixRun = runs.find((r) => r.command === "fix")
  const validateRun = runs.find((r) => r.command === "validate")
  const [data, setData] = useState<Data>()
  const [modalRun, setModalRun] = useState<Run>()

  useEffect(() => {
    setData(undefined)
    if (scan)
      void api<Run>("/runs/" + scan.id)
        .then((r) => setData(r.result?.report))
        .catch(error)
  }, [scan?.id, project.id, error])

  const summary = data?.summary || {}
  const activeFindings = (data?.findings || []).filter((f: Data) => f.status !== "waived")
  const confirmedBlockers = summary.confirmed_blockers ?? (scan ? 0 : null)
  const safeAutoCount = activeFindings.filter((f: Data) => f.fix_policy === "safe_auto").length
  const configured = Boolean(project.migration?.from_version && project.migration?.to_version)

  let nextAction: {
    title: string
    desc: string
    label: string
    link: string
    kind: "info" | "warning" | "error" | "success"
  }

  if (!configured) {
    nextAction = {
      title: "Finish workspace setup",
      desc: "Confirm target Odoo version and Community source path before scanning.",
      label: "Open settings",
      link: "/settings",
      kind: "warning",
    }
  } else if (!scan) {
    nextAction = {
      title: "Run your first scan",
      desc: "Analyze your custom addons to detect breaking changes and eligible auto-fixes.",
      label: "Start scan",
      link: "/scan",
      kind: "info",
    }
  } else if (safeAutoCount > 0 && (!fixRun || !fixRun.applied)) {
    nextAction = {
      title: `${safeAutoCount} safe auto-fix${safeAutoCount === 1 ? "" : "es"} ready`,
      desc: "Preview line-by-line diffs and apply mechanical fixes automatically.",
      label: "Review safe fixes",
      link: "/fixes",
      kind: "info",
    }
  } else if (confirmedBlockers && confirmedBlockers > 0) {
    nextAction = {
      title: `${confirmedBlockers} confirmed blocker${confirmedBlockers === 1 ? "" : "s"} remaining`,
      desc: "Inspect blockers in Issues or ignore verified items.",
      label: "Review issues",
      link: "/scan",
      kind: "error",
    }
  } else if (!validateRun || validateRun.state !== "completed") {
    nextAction = {
      title: "Validate upgraded code",
      desc: "Verify Python syntax, manifest structure, and imports.",
      label: "Run validation",
      link: "/validation",
      kind: "info",
    }
  } else {
    nextAction = {
      title: "Upgrade checks completed",
      desc: "Compare scan reports or inspect baselines before deploying.",
      label: "Open reports",
      link: "/reports",
      kind: "success",
    }
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "1rem" }}>
      <PageHeader title="Overview" />

      <ActionBanner
        kind={nextAction.kind}
        title={nextAction.title}
        description={nextAction.desc}
        actionLink={
          <Link
            to={nextAction.link}
            className={`om--btn om--btn--sm ${nextAction.kind === "error" ? "om--btn--danger" : "om--btn--primary"}`}
            style={{ textDecoration: "none" }}
          >
            {nextAction.label} →
          </Link>
        }
      />

      <div>
        <SectionHeader title="Migration Readiness" />
        <div className="stat-grid">
          {[
            ["confirmed_blockers", "Confirmed blockers", "danger"],
            ["total_active", "Active issues", "warning"],
            ["high_confidence_review", "High-confidence review", "neutral"],
            ["total_waived", "Ignored issues", "neutral"],
          ].map(([key, label, status]) => (
            <StatTile
              key={key}
              label={label}
              value={scan ? summary[key] ?? 0 : "—"}
              status={status as "neutral" | "danger" | "warning"}
              onClick={scan ? () => navigate("/scan") : undefined}
            />
          ))}
        </div>
        {scan && ((summary.total_active ?? 0) + (summary.total_waived ?? 0)) > 0 && (() => {
          const blockers = Number(summary.confirmed_blockers ?? 0)
          const activeOther = Math.max(0, Number(summary.total_active ?? 0) - blockers)
          const waived = Number(summary.total_waived ?? 0)
          const total = Math.max(1, blockers + activeOther + waived)
          return (
            <div className="triage-dist-wrap" aria-label="Findings distribution">
              <div className="triage-dist-bar">
                {blockers > 0 && <div className="triage-dist-seg--blocker" style={{ width: `${(blockers / total) * 100}%` }} />}
                {activeOther > 0 && <div className="triage-dist-seg--active" style={{ width: `${(activeOther / total) * 100}%` }} />}
                {waived > 0 && <div className="triage-dist-seg--waived" style={{ width: `${(waived / total) * 100}%` }} />}
              </div>
              <div className="triage-dist-legend">
                <span><i className="triage-dist-dot triage-dist-seg--blocker" />Confirmed blockers: {blockers}</span>
                <span><i className="triage-dist-dot triage-dist-seg--active" />Other active: {activeOther}</span>
                <span><i className="triage-dist-dot triage-dist-seg--waived" />Waived: {waived}</span>
              </div>
            </div>
          )
        })()}
      </div>

      <Panel
        title="Recent activity"
        actions={
          <Link to="/reports?tab=runs" className="om--btn om--btn--sm om--btn--ghost" style={{ textDecoration: "none" }}>
            View all {runs.length} runs
          </Link>
        }
      >
        {runs.length ? (
          <RunList runs={runs.slice(0, 5)} onSelect={(r) => setModalRun(r)} />
        ) : (
          <Empty title="No runs yet" compact>
            Start with Step 1 (Scan) to inspect your modules.
          </Empty>
        )}
      </Panel>

      <Modal
        open={Boolean(modalRun)}
        onRequestClose={() => setModalRun(undefined)}
        modalHeading={modalRun ? `${runIdentifier(modalRun, project.name, runs)} · ${modalRun.command}` : "Run details"}
        passiveModal
        size="lg"
      >
        {modalRun && <RunView run={modalRun} rules={rules} />}
      </Modal>
    </div>
  )
}
