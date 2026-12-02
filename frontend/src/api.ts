export type Data = Record<string, any>
export type Project = {
  id: string
  name: string
  root: string
  config_path: string
  workflow?: { step: number; runs: Record<string, string>; skip_fix: boolean }
  migration?: { from_version: number; to_version: number }
}
export type Run = { id: string; project_id: string; project_name?: string; run_number?: number; command: string; state: string; options: Data; command_text: string; cwd: string; created_at: string; started_at?: string; finished_at?: string; exit_code?: number; events: {at:string; message:string}[]; result?: Data; applied?: boolean; can_rollback?: boolean; rolled_back?: boolean; rolled_back_at?: string; progress?: { phase?: string; processed: number; total: number; current_file?: string; state?: string } }
let csrf = ""
export async function api<T = Data>(path: string, body?: unknown, method?: string): Promise<T> {
  const response = await fetch("/api/v1" + path, {
    method: method || (body === undefined ? "GET" : "POST"),
    headers: { "Content-Type": "application/json", "X-Migrator-CSRF": csrf },
    ...(body === undefined ? {} : { body: JSON.stringify(body) }),
  })
  const value = await response.json()
  if (!response.ok) throw new Error(typeof value.detail === "string" ? value.detail : JSON.stringify(value.detail))
  return value
}
export async function session() { csrf = (await api("/session")).csrf }
export const pretty = (value: unknown) => JSON.stringify(value, null, 2)
export const lines = (value: string) => value.split("\n").map(x => x.trim()).filter(Boolean)
