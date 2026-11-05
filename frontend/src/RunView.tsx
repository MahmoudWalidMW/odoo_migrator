import { useState } from "react"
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
import { type Run, type Data, pretty } from "./api"
import { DataTable, Panel, Status, StatTile } from "./ui"
import { Findings } from "./Findings"
import { DiffView } from "./DiffView"

function shellQuote(value: string) {
  return "'" + value.replaceAll("'", "'\\''") + "'"
}

export function RunView({ run, rules }: { run: Run; rules: Data[] }) {
  const result = run.result
  const [copied, setCopied] = useState(false)

  const seconds = run.started_at
    ? Math.max(
        0,
        Math.floor(
          (new Date(run.finished_at || Date.now()).getTime() -
            new Date(run.started_at).getTime()) /
            1000,
        ),
      )
    : 0

  const copyCommand = () => {
    const full = "cd " + shellQuote(run.cwd) + "\n" + run.command_text
    void navigator.clipboard.writeText(full)
    setCopied(true)
    setTimeout(() => setCopied(false), 2000)
  }

  const accounting = result?.summary || result?.accounting

  return (
    <Stack gap="4">
      <Panel
        title={`${run.command.toUpperCase()} Execution`}
        subtitle={new Date(run.created_at).toLocaleString()}
        badge={<Status value={run.state} />}
        actions={
          <HStack gap="2">
            <Button
              size="xs"
              variant="outline"
              borderColor="border.default"
              onClick={copyCommand}
            >
              {copied ? "Copied!" : "Copy CLI command"}
            </Button>
            {result && (
              <Button size="xs" variant="outline" borderColor="border.default" asChild>
                <a href={`/api/v1/runs/${run.id}/download`} download>
                  Download JSON
                </a>
              </Button>
            )}
          </HStack>
        }
      >
        {/* Run Metadata Strip */}
        <Flex
          p="3"
          bg="bg.subtle"
          borderWidth="1px"
          borderColor="border.subtle"
          rounded="md"
          gap="4"
          flexWrap="wrap"
          align="center"
        >
          <HStack gap="1.5">
            <Text fontSize="2xs" color="fg.muted" textTransform="uppercase">
              Exit Code:
            </Text>
            <Badge
              size="sm"
              variant="subtle"
              colorPalette={run.exit_code === 0 ? "green" : run.exit_code !== undefined ? "red" : "gray"}
              fontFamily="mono"
              fontSize="2xs"
            >
              {run.exit_code !== undefined ? `exit ${run.exit_code}` : "running"}
            </Badge>
          </HStack>

          <HStack gap="1.5">
            <Text fontSize="2xs" color="fg.muted" textTransform="uppercase">
              Duration:
            </Text>
            <Text fontSize="xs" fontFamily="mono" fontWeight="medium" color="fg.default">
              {seconds}s
            </Text>
          </HStack>

          <HStack gap="1.5" minW="0" flex="1">
            <Text fontSize="2xs" color="fg.muted" textTransform="uppercase">
              Directory:
            </Text>
            <Text
              fontSize="xs"
              fontFamily="mono"
              color="fg.muted"
              truncate
              title={run.cwd}
            >
              {run.cwd}
            </Text>
          </HStack>
        </Flex>

        {/* Command Box */}
        <Box>
          <Text fontSize="2xs" fontWeight="semibold" textTransform="uppercase" color="fg.muted" mb="1">
            Command Invocation
          </Text>
          <Box
            p="3"
            bg="bg.canvas"
            borderWidth="1px"
            borderColor="border.subtle"
            rounded="md"
            fontFamily="mono"
            fontSize="xs"
            color="fg.default"
            whiteSpace="pre-wrap"
            wordBreak="break-all"
            overflowX="auto"
          >
            <Text as="span" color="blue.500" userSelect="none" mr="2">
              $
            </Text>
            {run.command_text}
          </Box>
        </Box>

        {/* Execution Events */}
        {run.events.length > 0 && (
          <Box>
            <Text fontSize="2xs" fontWeight="semibold" textTransform="uppercase" color="fg.muted" mb="1.5">
              Execution Timeline ({run.events.length} events)
            </Text>
            <Stack
              gap="1"
              maxH="48"
              overflowY="auto"
              p="2.5"
              bg="bg.subtle"
              borderWidth="1px"
              borderColor="border.subtle"
              rounded="md"
            >
              {run.events.map((event, i) => (
                <HStack key={i} gap="2" fontSize="2xs" fontFamily="mono" align="start">
                  <Text color="fg.muted" w="16" flexShrink={0}>
                    {new Date(event.at).toLocaleTimeString()}
                  </Text>
                  <Text color="fg.default" wordBreak="break-word">
                    {event.message}
                  </Text>
                </HStack>
              ))}
            </Stack>
          </Box>
        )}

        {/* Error Callout */}
        {result?.error && (
          <Box
            p="3"
            bg="red.subtle"
            borderLeftWidth="3px"
            borderColor="red.500"
            roundedRight="md"
          >
            <Text fontSize="xs" fontWeight="semibold" color="red.600" mb="1">
              Operation Error
            </Text>
            <Text fontSize="xs" color="fg.default" fontFamily="mono" whiteSpace="pre-wrap">
              {result.error}
            </Text>
          </Box>
        )}

        {/* Summary Metric Tiles */}
        {accounting && (
          <Box>
            <Text fontSize="2xs" fontWeight="semibold" textTransform="uppercase" color="fg.muted" mb="2">
              Operation Metrics
            </Text>
            <SimpleGrid columns={{ base: 2, sm: 3, md: 4, lg: 6 }} gap="2.5">
              {Object.entries(accounting)
                .filter(([, v]) => typeof v !== "object")
                .map(([key, v]) => (
                  <StatTile
                    key={key}
                    label={key.replaceAll("_", " ")}
                    value={String(v)}
                    status={
                      key.includes("blocker") || key.includes("error") || key.includes("failed")
                        ? "danger"
                        : key.includes("applied") || key.includes("passed") || key.includes("safe")
                        ? "success"
                        : "neutral"
                    }
                  />
                ))}
            </SimpleGrid>
          </Box>
        )}

        {/* Result Checks Table (Doctor / Validate) */}
        {result?.checks && (
          <Box>
            <Text fontSize="2xs" fontWeight="semibold" textTransform="uppercase" color="fg.muted" mb="2">
              Diagnostics & Health Checks
            </Text>
            <DataTable
              rows={result.checks.map((c: Data) => ({
                ...c,
                status: c.passed ? "PASS" : "FAIL",
              }))}
              columns={[
                ["name", "Check"],
                ["status", "Status"],
                ["message", "Message"],
                ["details", "Details"],
              ]}
            />
          </Box>
        )}

        {/* Issues Table */}
        {result?.issues && (
          <Box>
            <Text fontSize="2xs" fontWeight="semibold" textTransform="uppercase" color="fg.muted" mb="2">
              Detected Issues
            </Text>
            <DataTable
              rows={result.issues}
              columns={[
                ["category", "Category"],
                ["file_path", "File"],
                ["line", "Line"],
                ["message", "Message"],
              ]}
            />
          </Box>
        )}

        {/* Results Table (Fixes) */}
        {result?.results && (
          <Box>
            <Text fontSize="2xs" fontWeight="semibold" textTransform="uppercase" color="fg.muted" mb="2">
              Fix Results
            </Text>
            <DataTable
              rows={result.results}
              columns={[
                ["file_path", "File"],
                ["rule_id", "Rule"],
                ["status", "Status"],
                ["reason", "Reason"],
              ]}
            />
          </Box>
        )}

        {/* Diagnostics Table */}
        {result?.diagnostics?.length > 0 && (
          <Box>
            <Text fontSize="2xs" fontWeight="semibold" textTransform="uppercase" color="fg.muted" mb="2">
              Diagnostics
            </Text>
            <DataTable
              rows={result?.diagnostics || []}
              columns={[
                ["code", "Code"],
                ["message", "Message"],
              ]}
            />
          </Box>
        )}

        {/* Baseline Table */}
        {result?.baseline && (
          <Box>
            <Text fontSize="2xs" fontWeight="semibold" textTransform="uppercase" color="fg.muted" mb="2">
              Baseline Entries
            </Text>
            <DataTable
              rows={result.baseline.entries}
              columns={[
                ["rule_id", "Rule"],
                ["file_path", "File"],
                ["reason", "Waiver reason"],
              ]}
            />
          </Box>
        )}

        {/* Rule Inspection */}
        {result?.rule && (
          <Box>
            <Text fontSize="2xs" fontWeight="semibold" textTransform="uppercase" color="fg.muted" mb="1">
              Rule Definition
            </Text>
            <Box
              as="pre"
              p="3"
              bg="bg.subtle"
              borderWidth="1px"
              borderColor="border.subtle"
              rounded="md"
              fontFamily="mono"
              fontSize="xs"
              whiteSpace="pre-wrap"
            >
              {pretty(result.rule)}
            </Box>
          </Box>
        )}
      </Panel>

      {/* Embedded Report Findings */}
      {result?.report && (
        <>
          <Findings report={result.report} rules={rules} />
          {result.report.diagnostics?.length > 0 && (
            <Panel title="Report Diagnostics">
              <DataTable
                rows={result.report.diagnostics}
                columns={[
                  ["code", "Code"],
                  ["message", "Message"],
                ]}
              />
            </Panel>
          )}
        </>
      )}

      {/* Embedded Diffs */}
      {result?.diffs && result.diffs.length > 0 && <DiffView items={result.diffs} />}
    </Stack>
  )
}
