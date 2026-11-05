import { useEffect, useState } from "react"
import {
  Badge,
  Box,
  Button,
  Code,
  Flex,
  HStack,
  SimpleGrid,
  Stack,
  Text,
} from "@chakra-ui/react"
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
    <Stack gap="4">
      {/* Saved Reports / Import */}
      <Panel
        title="Saved reports"
        badge={
          <Badge size="sm" variant="subtle" colorPalette="gray" fontFamily="mono">
            {reports.length} available
          </Badge>
        }
      >
        <Text fontSize="xs" color="fg.muted">
          Every scan and report run is archived. You can also import standalone JSON reports generated
          via the CLI to audit them in the web interface.
        </Text>

        <SimpleGrid columns={{ base: 1, md: 2 }} gap="3.5" alignItems="end">
          <Box>
            <PathField
              pid={project.id}
              label="Import JSON report"
              value={path}
              onChange={setPath}
            />
            <Button
              mt="2"
              size="xs"
              variant="outline"
              borderColor="border.default"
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
          </Box>

          <Box>
            <SelectField
              label="Report"
              value={selected}
              onChange={setSelected}
              options={options}
            />
          </Box>
        </SimpleGrid>
      </Panel>

      {/* Compare Scans */}
      <Panel
        title="Compare Scans"
        subtitle="Diff findings between two executions"
      >
        <SimpleGrid columns={{ base: 1, md: 2 }} gap="3.5">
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
        </SimpleGrid>

        <Flex justify="space-between" align="center" pt="1">
          <Button
            size="sm"
            colorPalette="gray"
            variant="solid"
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
            <Text fontSize="2xs" color="orange.600">
              Please choose two distinct reports to compare.
            </Text>
          )}
        </Flex>

        {comparison && (
          <Box pt="2">
            {!comparison.compatible ? (
              <Box
                p="3"
                bg="orange.subtle"
                borderLeftWidth="3px"
                borderColor="orange.500"
                roundedRight="md"
              >
                <Text fontSize="xs" fontWeight="semibold" color="orange.700" mb="1">
                  Incompatible Comparison
                </Text>
                <Text fontSize="xs" color="fg.default" mb="2">
                  These reports cannot establish which findings were resolved:
                </Text>
                <Stack gap="1">
                  {comparison.reasons?.map((r: string) => (
                    <Text key={r} fontSize="2xs" fontFamily="mono" color="fg.muted">
                      • {r}
                    </Text>
                  ))}
                </Stack>
              </Box>
            ) : (
              <Box>
                <Text fontSize="2xs" fontWeight="semibold" textTransform="uppercase" color="fg.muted" mb="2">
                  Comparison Summary
                </Text>
                <SimpleGrid columns={{ base: 2, sm: 4 }} gap="2.5">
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
                </SimpleGrid>
              </Box>
            )}
          </Box>
        )}
      </Panel>

      {/* Comparison Sections */}
      {comparison?.compatible && (
        <Stack gap="4">
          <Panel
            title="Resolved"
            badge={
              <Badge size="sm" variant="subtle" colorPalette="green">
                {comparison.resolved.length} resolved
              </Badge>
            }
          >
            <Findings report={{ findings: comparison.resolved }} rules={rules} />
          </Panel>

          <Panel
            title="Persistent"
            badge={
              <Badge size="sm" variant="subtle" colorPalette="gray">
                {comparison.persistent.length} persistent
              </Badge>
            }
          >
            <Findings report={{ findings: comparison.persistent }} rules={rules} />
          </Panel>

          <Panel
            title="New"
            badge={
              <Badge
                size="sm"
                variant="subtle"
                colorPalette={comparison.new.length > 0 ? "red" : "gray"}
              >
                {comparison.new.length} new
              </Badge>
            }
          >
            <Findings report={{ findings: comparison.new }} rules={rules} />
          </Panel>

          {comparison.waiver_changes?.length > 0 && (
            <Panel title="Waiver Changes">
              <Stack gap="1.5">
                {comparison.waiver_changes.map((x: Data) => (
                  <HStack
                    key={x.after.fingerprint}
                    p="2"
                    bg="bg.subtle"
                    rounded="sm"
                    fontSize="xs"
                    fontFamily="mono"
                    justify="space-between"
                  >
                    <Text color="fg.default">
                      {x.after.file_path} · <Code fontSize="2xs">{x.after.rule_id}</Code>
                    </Text>
                    <Badge size="sm" variant="outline">
                      {x.before.status} → {x.after.status}
                    </Badge>
                  </HStack>
                ))}
              </Stack>
            </Panel>
          )}
        </Stack>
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
    </Stack>
  )
}
