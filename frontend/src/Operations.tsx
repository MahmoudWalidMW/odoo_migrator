import { useEffect, useState } from "react"
import {
  Badge,
  Box,
  Button,
  Checkbox,
  Collapsible,
  Dialog,
  Flex,
  Heading,
  HStack,
  Portal,
  SimpleGrid,
  Stack,
  Text,
} from "@chakra-ui/react"
import { api, lines, type Data, type Run } from "./api"
import { useApp } from "./context"
import { Empty, Panel, PathField, SelectField, TextField } from "./ui"
import { RunView } from "./RunView"

export function Toggle({
  label,
  value,
  onChange,
}: {
  label: string
  value: boolean
  onChange: (v: boolean) => void
}) {
  return (
    <Checkbox.Root checked={value} onCheckedChange={(e) => onChange(e.checked === true)} cursor="pointer">
      <Checkbox.HiddenInput />
      <Checkbox.Control />
      <Checkbox.Label fontSize="xs" color="fg.default" userSelect="none" cursor="pointer">
        {label}
      </Checkbox.Label>
    </Checkbox.Root>
  )
}

export function Operation({
  command,
  workflowStep,
  title,
}: {
  command: string
  workflowStep?: number
  title?: string
}) {
  const { project, runs, rules, start, error } = useApp()
  const [options, setOptions] = useState<Data>({})
  const [selected, setSelected] = useState("")
  const [detail, setDetail] = useState<Run>()
  const [busy, setBusy] = useState(false)
  const [confirm, setConfirm] = useState(false)

  const relevant = runs.filter((r) => r.command === command)
  const id = selected || relevant[0]?.id
  const state = relevant.find((r) => r.id === id)?.state
  const set = (key: string, value: unknown) => setOptions((v) => ({ ...v, [key]: value }))

  useEffect(() => {
    setOptions({})
    setSelected("")
    setDetail(undefined)
  }, [project.id, command])

  useEffect(() => {
    if (!id) {
      setDetail(undefined)
      return
    }
    let live = true
    const load = () =>
      api<Run>("/runs/" + id)
        .then((r) => {
          if (live) setDetail(r)
        })
        .catch(error)
    void load()
    const timer = setInterval(() => {
      if (state === "queued" || state === "running") void load()
    }, 1000)
    return () => {
      live = false
      clearInterval(timer)
    }
  }, [id, state, project.id])

  async function launch(mode?: string) {
    setBusy(true)
    try {
      let opts = { ...options }
      let previewId: string | undefined
      if (command === "fix") {
        if (mode === "safe") {
          if (!detail) return
          // Apply the exact reviewed selection, not current form edits.
          opts = {
            ...detail.options,
            safe: true,
            propose: false,
            allow_dirty: !!options.allow_dirty,
            backup_dir: options.backup_dir || undefined,
          }
          previewId = detail.id
        } else opts = { ...opts, propose: true, safe: false }
      }
      const run = await start(command, opts, previewId, workflowStep)
      if (run) setSelected(run.id)
      setConfirm(false)
    } finally {
      setBusy(false)
    }
  }

  const text = (key: string, label: string, help?: string, multiline = false) => (
    <TextField
      label={label}
      value={Array.isArray(options[key]) ? options[key].join("\n") : String(options[key] ?? "")}
      onChange={(v) => set(key, multiline ? lines(v) : v)}
      help={help}
      multiline={multiline}
    />
  )

  const path = (key: string, label: string, help?: string) => (
    <PathField
      pid={project.id}
      label={label}
      value={options[key] || ""}
      onChange={(v) => set(key, v)}
      help={help}
    />
  )

  const defaultTitles: Record<string, string> = {
    scan: "Scan your addons",
    fix: "Review and apply safe fixes",
    validate: "Validate project",
    doctor: "Environment health",
    index: "Target source index",
    baseline: "Create a baseline",
    report: "Open a saved report",
    explain: "Explain a migration rule",
  }

  const advanced = command !== "explain" && command !== "report"
  const previewFiles = (detail?.result?.diffs ?? []).map((d: Data) => d.file_path)
  const selectedFiles = Array.isArray(options.files) ? options.files : []
  const allPreviewFilesSelected =
    previewFiles.length > 0 && previewFiles.every((filePath: string) => selectedFiles.includes(filePath))

  return (
    <Stack gap="4">
      {/* Configuration & Trigger Card */}
      <Panel
        title={title || defaultTitles[command] || `${command.toUpperCase()} Configuration`}
        badge={
          <Badge size="sm" variant="outline" fontFamily="mono" fontSize="2xs">
            {command}
          </Badge>
        }
      >
        {command === "scan" && (
          <Stack gap="3">
            <SimpleGrid columns={{ base: 1, md: 2 }} gap="3.5">
              {path("baseline", "Baseline file (optional)")}
              <SelectField
                label="Fail-on threshold"
                value={options.fail_on || "confirmed"}
                onChange={(v) => set("fail_on", v)}
                options={[
                  ["confirmed", "Confirmed blockers"],
                  ["high", "High confidence"],
                  ["review", "Any review finding"],
                ]}
              />
              {path("output_file", "JSON output (optional)")}
            </SimpleGrid>
          </Stack>
        )}

        {command === "fix" && (
          <Stack gap="3.5">
            <Box
              p="3"
              bg="bg.subtle"
              borderLeftWidth="3px"
              borderColor="blue.500"
              roundedRight="md"
            >
              <Text fontSize="xs" color="fg.default">
                Preview first. Only allowlisted mechanical fixes can be applied automatically. Python field
                states and complex overrides require manual developer review.
              </Text>
            </Box>

            {path("target_path", "Target module or directory (optional)")}

            <SimpleGrid columns={{ base: 1, md: 2 }} gap="3.5">
              {text(
                "files",
                "Selected file paths",
                "One path per line. Empty means all files in the target.",
                true,
              )}
              {text(
                "rules",
                "Selected rule IDs",
                "One rule per line. Empty means all active rules.",
                true,
              )}
            </SimpleGrid>

            {detail?.result?.diffs?.length > 0 && (
              <Box
                p="3.5"
                bg="bg.subtle"
                borderWidth="1px"
                borderColor="border.subtle"
                rounded="md"
              >
                <Flex align="center" justify="space-between" gap="3" mb="2">
                  <Text fontSize="xs" fontWeight="semibold" color="fg.default">
                    Quick selection from current preview
                  </Text>
                  <Button
                    size="xs"
                    variant="outline"
                    onClick={() => set("files", allPreviewFilesSelected ? [] : previewFiles)}
                  >
                    {allPreviewFilesSelected ? "Clear all" : "Select all"}
                  </Button>
                </Flex>
                <Stack gap="2">
                  {detail?.result?.diffs?.map((d: Data) => (
                    <Toggle
                      key={d.file_path}
                      label={d.file_path}
                      value={(options.files || []).includes(d.file_path)}
                      onChange={(on) =>
                        set(
                          "files",
                          on
                            ? [...(options.files || []), d.file_path]
                            : (options.files || []).filter((p: string) => p !== d.file_path),
                        )
                      }
                    />
                  ))}
                </Stack>
                <Text fontSize="2xs" color="fg.muted" mt="2">
                  Generate a new preview after modifying file selection.
                </Text>
              </Box>
            )}

            <Collapsible.Root>
              <Collapsible.Trigger asChild>
                <Button size="xs" variant="plain" alignSelf="start">
                  Apply options
                </Button>
              </Collapsible.Trigger>
              <Collapsible.Content>
                <Stack gap="3" pt="2" p="3" bg="bg.subtle" rounded="md" mt="1">
                  {path("backup_dir", "Backup directory (optional)")}
                  <Toggle
                    label="Allow an uncommitted Git working tree for this application"
                    value={!!options.allow_dirty}
                    onChange={(v) => set("allow_dirty", v)}
                  />
                </Stack>
              </Collapsible.Content>
            </Collapsible.Root>
          </Stack>
        )}

        {command === "validate" && (
          <Box p="3" bg="bg.subtle" rounded="md">
            <Toggle
              label="Check idempotence (no safe fixes remain)"
              value={!!options.idempotence}
              onChange={(v) => set("idempotence", v)}
            />
          </Box>
        )}

        {command === "index" && (
          <Stack gap="3">
            {path(
              "cache_path",
              "Index cache path (optional)",
              "Default: .odoo-migrator/cache/target-v19-index.json",
            )}
            <Toggle
              label="Force a complete index rebuild"
              value={!!options.force}
              onChange={(v) => set("force", v)}
            />
          </Stack>
        )}

        {command === "baseline" && (
          <Stack gap="3">
            {path(
              "output",
              "Baseline output",
              "Default: .odoo-migrator/baseline.json",
            )}
            {text(
              "reason",
              "Waiver reason",
              "Required for blocker and high-confidence findings.",
            )}
            <Toggle
              label="Overwrite an existing baseline"
              value={!!options.force}
              onChange={(v) => set("force", v)}
            />
          </Stack>
        )}

        {command === "report" && path("input_file", "Report JSON path")}

        {command === "explain" && (
          <SelectField
            label="Rule"
            value={options.rule_id || ""}
            onChange={(v) => set("rule_id", v)}
            options={[
              ["", "Select a rule"],
              ...rules.map(
                (r) => [r.rule_id, r.rule_id + " · " + r.title] as [string, string],
              ),
            ]}
          />
        )}

        {advanced && (
          <Collapsible.Root>
            <Collapsible.Trigger asChild>
              <Button size="xs" variant="plain" alignSelf="start">
                Temporary configuration overrides
              </Button>
            </Collapsible.Trigger>
            <Collapsible.Content>
              <Stack gap="3" pt="2" p="3.5" bg="bg.subtle" rounded="md" mt="1">
                <Text fontSize="2xs" color="fg.muted">
                  These override values affect this operation only and will not be saved to TOML.
                </Text>
                {path("config", "Configuration file (optional)")}
                {command !== "index" &&
                  text("addons_paths", "Addons paths", "One path per line.", true)}
                <SimpleGrid columns={{ base: 1, md: 2 }} gap="3">
                  {path("community_path", "Community source (optional)")}
                  {path("enterprise_path", "Enterprise source (optional)")}
                </SimpleGrid>
                {!["doctor", "index"].includes(command) && (
                  <SimpleGrid columns={2} gap="3">
                    <TextField
                      label="From version override"
                      type="number"
                      value={String(options.from_version || "")}
                      onChange={(v) => set("from_version", v ? Number(v) : undefined)}
                    />
                    <TextField
                      label="To version override"
                      type="number"
                      value={String(options.to_version || "")}
                      onChange={(v) => set("to_version", v ? Number(v) : undefined)}
                    />
                  </SimpleGrid>
                )}
              </Stack>
            </Collapsible.Content>
          </Collapsible.Root>
        )}

        {/* Action Row */}
        <Flex justify="space-between" align="center" pt="2" flexWrap="wrap" gap="2.5">
          <HStack gap="2.5" flexWrap="wrap">
            <Button
              size="sm"
              colorPalette="gray"
              variant="solid"
              loading={busy}
              onClick={() => void launch()}
            >
              {command === "fix" ? "Generate preview" : "Run " + command}
            </Button>
            {command === "fix" && (
              <Button
                size="sm"
                variant="outline"
                disabled={
                  busy ||
                  !detail?.options?.propose ||
                  detail.state !== "completed" ||
                  detail.applied ||
                  !detail.result?.diffs?.length
                }
                onClick={() => setConfirm(true)}
              >
                Apply reviewed preview
              </Button>
            )}
          </HStack>

          {relevant.length > 0 && (
            <Box minW="48">
              <SelectField
                label="Operation results"
                value={id || ""}
                onChange={setSelected}
                options={relevant.map((r) => [
                  r.id,
                  new Date(r.created_at).toLocaleTimeString() + " · " + r.state,
                ])}
              />
            </Box>
          )}
        </Flex>
      </Panel>

      {/* Output / Result Viewer */}
      {detail ? (
        <RunView run={detail} rules={rules} />
      ) : (
        <Empty title={`No ${command} operations yet`}>
          Trigger an execution above to view results and diagnostics.
        </Empty>
      )}

      {/* Fix Confirmation Modal */}
      <Dialog.Root open={confirm} onOpenChange={(e) => setConfirm(e.open)} size="lg">
        <Portal>
          <Dialog.Backdrop />
          <Dialog.Positioner>
            <Dialog.Content bg="bg.panel" borderColor="border.default">
              <Dialog.Header borderBottomWidth="1px" borderColor="border.subtle" py="3.5" px="4.5">
                <Dialog.Title fontSize="md" fontWeight="semibold" color="fg.default">
                  Apply reviewed fixes
                </Dialog.Title>
              </Dialog.Header>
              <Dialog.Body py="4" px="4.5">
                <Stack gap="3.5">
                  <Box
                    p="3"
                    bg="orange.subtle"
                    borderLeftWidth="3px"
                    borderColor="orange.500"
                    roundedRight="md"
                  >
                    <Text fontSize="xs" color="fg.default">
                      This writes the exact reviewed selection to disk. A new preview will be required if
                      source files or configuration are altered.
                    </Text>
                  </Box>

                  <Box p="3" bg="bg.subtle" rounded="md" borderWidth="1px" borderColor="border.subtle">
                    <Heading size="xs" color="fg.default" mb="1.5">
                      {detail?.result?.diffs?.length || 0} files ·{" "}
                      {detail?.result?.accounting?.patches_proposed || 0} patches
                    </Heading>
                    <Stack gap="1" maxH="32" overflowY="auto">
                      {detail?.result?.diffs?.map((d: Data) => (
                        <Text key={d.file_path} fontSize="2xs" fontFamily="mono" color="fg.muted">
                          {d.file_path}
                        </Text>
                      ))}
                    </Stack>
                  </Box>

                  <Box fontSize="xs">
                    <Text color="fg.muted">Rules:</Text>
                    <Text fontFamily="mono" color="fg.default">
                      {Array.from(
                        new Set(
                          (detail?.result?.results || [])
                            .filter((r: Data) => r.status === "applied")
                            .map((r: Data) => r.rule_id),
                        ),
                      ).join(", ") || "None"}
                    </Text>
                  </Box>

                  <HStack justify="space-between" fontSize="xs">
                    <Text color="fg.muted">
                      Backup:{" "}
                      <Text as="span" color="fg.default">
                        {options.backup_dir || "No backup directory selected"}
                      </Text>
                    </Text>
                    <Text color="fg.muted">
                      Allow dirty worktree:{" "}
                      <Text as="span" fontWeight="semibold" color={options.allow_dirty ? "orange.600" : "fg.default"}>
                        {options.allow_dirty ? "Yes" : "No"}
                      </Text>
                    </Text>
                  </HStack>
                </Stack>
              </Dialog.Body>
              <Dialog.Footer
                borderTopWidth="1px"
                borderColor="border.subtle"
                py="3"
                px="4.5"
              >
                <Button size="xs" variant="outline" onClick={() => setConfirm(false)}>
                  Cancel
                </Button>
                <Button
                  size="xs"
                  colorPalette="gray"
                  variant="solid"
                  loading={busy}
                  onClick={() => {
                    void launch("safe")
                    set("allow_dirty", false)
                  }}
                >
                  Apply fixes
                </Button>
              </Dialog.Footer>
            </Dialog.Content>
          </Dialog.Positioner>
        </Portal>
      </Dialog.Root>
    </Stack>
  )
}
