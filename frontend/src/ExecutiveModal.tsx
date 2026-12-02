import { useEffect, useState } from "react"
import { Button, Modal } from "./ds"
import { api, type Data } from "./api"
import { SelectField, TextField } from "./ui"

type AgencyPrefs = {
  brand_name?: string
  hourly_rate?: string
  currency?: string
}

function readAgencyPrefs(): AgencyPrefs {
  try {
    const raw = localStorage.getItem("migrator-agency-prefs")
    return raw ? JSON.parse(raw) : {}
  } catch {
    return {}
  }
}

export function ExecutiveModal({
  open,
  onClose,
  runId,
  projectName,
}: {
  open: boolean
  onClose: () => void
  runId?: string
  projectName: string
}) {
  const init = readAgencyPrefs()
  const [brandName, setBrandName] = useState(init.brand_name || "")
  const [clientName, setClientName] = useState("")
  const [hourlyRate, setHourlyRate] = useState(init.hourly_rate || "")
  const [currency, setCurrency] = useState(init.currency || "USD")
  const [audit, setAudit] = useState<Data | null>(null)
  const [loading, setLoading] = useState(false)
  const [err, setErr] = useState("")

  useEffect(() => {
    try {
      localStorage.setItem(
        "migrator-agency-prefs",
        JSON.stringify({ brand_name: brandName, hourly_rate: hourlyRate, currency }),
      )
    } catch {}
  }, [brandName, hourlyRate, currency])

  const parsedRate = Number(hourlyRate) > 0 ? Number(hourlyRate) : 0

  const buildQuery = (extra?: Record<string, string>) => {
    const qs = new URLSearchParams({
      brand_name: brandName,
      client_name: clientName,
      hourly_rate: String(parsedRate),
      currency,
      ...(extra || {}),
    })
    return qs.toString()
  }

  useEffect(() => {
    setClientName("")
  }, [projectName])

  useEffect(() => {
    if (!open || !runId) {
      setAudit(null)
      return
    }
    let live = true
    setLoading(true)
    setErr("")
    const timer = window.setTimeout(() => {
      void api<Data>(`/runs/${runId}/executive-audit?${buildQuery()}`)
        .then((res) => {
          if (live) setAudit(res)
        })
        .catch((e) => {
          if (live) setErr(e instanceof Error ? e.message : String(e))
        })
        .finally(() => {
          if (live) setLoading(false)
        })
    }, 180)
    return () => {
      live = false
      window.clearTimeout(timer)
    }
  }, [open, runId, brandName, clientName, hourlyRate, currency])

  const kpis = audit?.kpis

  return (
    <Modal
      open={open}
      onRequestClose={onClose}
      modalHeading={`Executive Audit & Quote — ${projectName}`}
      passiveModal
      size="md"
    >
      <div style={{ display: "flex", flexDirection: "column", gap: "0.875rem", paddingTop: "0.25rem" }}>
        <p style={{ margin: 0, fontSize: "0.8125rem", color: "var(--om-text-secondary)", lineHeight: 1.45 }}>
          Generate a client-ready White-Label PDF/Print summary or Excel effort matrix for stakeholders and non-technical reviewers.
        </p>

        <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "0.75rem" }}>
          <TextField
            label="Prepared by (Agency / Brand)"
            value={brandName}
            onChange={setBrandName}
            help="Shown at the top of the report"
          />
          <TextField
            label="Client name (optional)"
            value={clientName}
            onChange={setClientName}
          />
          <TextField
            label="Hourly rate (optional)"
            value={hourlyRate}
            onChange={setHourlyRate}
            help="Leave 0 for hours-only estimate"
          />
          <SelectField
            label="Currency"
            value={currency}
            onChange={setCurrency}
            options={[
              ["USD", "USD ($)"],
              ["EUR", "EUR (€)"],
              ["GBP", "GBP (£)"],
              ["EGP", "EGP"],
              ["SAR", "SAR"],
              ["AED", "AED"],
            ]}
          />
        </div>

        {err && (
          <div style={{ fontSize: "0.75rem", color: "var(--om-support-error)" }}>{err}</div>
        )}

        {loading && (
          <div style={{ fontSize: "0.8125rem", color: "var(--om-text-secondary)" }}>
            Calculating module effort matrix…
          </div>
        )}

        {kpis && (
          <div className="run-metrics-grid">
            <div className="run-metric-card run-metric-card--success">
              <span className="run-metric-label">Automation Coverage</span>
              <strong>{kpis.automation_coverage_pct}%</strong>
              <span style={{ fontSize: "0.75rem", color: "var(--om-text-secondary)" }}>
                ~{kpis.hours_saved_by_automation}h saved
              </span>
            </div>
            <div className="run-metric-card run-metric-card--neutral">
              <span className="run-metric-label">Estimated Effort</span>
              <strong>{kpis.expected_hours}h</strong>
              <span style={{ fontSize: "0.75rem", color: "var(--om-text-secondary)" }}>
                Range: {kpis.min_hours}h – {kpis.max_hours}h
              </span>
            </div>
            <div className={`run-metric-card run-metric-card--${kpis.confirmed_blockers > 0 ? "danger" : "neutral"}`}>
              <span className="run-metric-label">Modules / Risk</span>
              <strong>{kpis.total_modules} mod</strong>
              <span style={{ fontSize: "0.75rem", color: "var(--om-text-secondary)" }}>
                {String(kpis.overall_risk || "").toUpperCase()}
              </span>
            </div>
            {parsedRate > 0 && kpis.expected_cost !== null && (
              <div className="run-metric-card run-metric-card--neutral">
                <span className="run-metric-label">Estimated Quote</span>
                <strong>{currency} {Number(kpis.expected_cost).toLocaleString()}</strong>
              </div>
            )}
          </div>
        )}

        {runId && (
          <div style={{ display: "flex", gap: "0.625rem", flexWrap: "wrap", paddingTop: "0.25rem" }}>
            <a
              href={`/api/v1/runs/${runId}/executive-export?${buildQuery({ format: "html" })}`}
              target="_blank"
              rel="noopener noreferrer"
              className="om--btn om--btn--md om--btn--primary"
              style={{ textDecoration: "none" }}
            >
              Open Printable Report (PDF)
            </a>
            <a
              href={`/api/v1/runs/${runId}/executive-export?${buildQuery({ format: "xls" })}`}
              download
              className="om--btn om--btn--md om--btn--tertiary"
              style={{ textDecoration: "none" }}
            >
              Download Excel Matrix (.xls)
            </a>
            <Button size="md" kind="ghost" onClick={onClose}>
              Close
            </Button>
          </div>
        )}
      </div>
    </Modal>
  )
}
