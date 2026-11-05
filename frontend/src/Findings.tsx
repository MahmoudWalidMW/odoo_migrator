import { useMemo, useState } from "react"
import {
  Badge,
  Box,
  Button,
  Code,
  Drawer,
  Flex,
  Heading,
  HStack,
  Portal,
  SimpleGrid,
  Stack,
  Table,
  Text,
} from "@chakra-ui/react"
import { type Data, pretty } from "./api"
import { Empty, Panel, SelectField, Status, TextField } from "./ui"

export function findingGroup(f: Data) {
  if (f.scope === "test") return "test_only"
  if (f.scope === "demo") return "demo_only"
  if (["vendor", "description", "generated"].includes(f.scope)) return "vendor_description"
  if (f.impact === "blocker" && f.confidence === "confirmed") return "confirmed_blockers"
  if (f.fix_policy === "safe_auto" && f.fix_risk === "mechanical") return "safe_fixes_available"
  if (["behavior", "security"].includes(f.impact)) return "behavior_security_review"
  if (f.impact === "deprecation") return "deprecations"
  if (["high", "confirmed"].includes(f.confidence)) return "high_confidence_review"
  return "low_confidence"
}

export function Findings({ report, rules }: { report: Data; rules: Data[] }) {
  const [query, setQuery] = useState("")
  const [filters, setFilters] = useState<Record<string, string>>({})
  const [page, setPage] = useState(0)
  const [selected, setSelected] = useState<Data>()

  const findings: Data[] = report.findings || []
  const moduleName = (f: Data) => f.metadata?.module || f.file_path.split("/")[0]
  const value = (f: Data, key: string) =>
    key === "group" ? findingGroup(f) : key === "module" ? moduleName(f) : f[key]

  const filtered = useMemo(() => {
    return findings.filter((f) => {
      if (!filters.status && f.status === "waived") return false
      return (
        (!query ||
          [f.title, f.rule_id, f.file_path, f.message]
            .join(" ")
            .toLowerCase()
            .includes(query.toLowerCase())) &&
        Object.entries(filters).every(([key, val]) => !val || value(f, key) === val)
      )
    })
  }, [findings, query, filters])

  const limit = 25
  const pages = Math.max(1, Math.ceil(filtered.length / limit))
  const current = Math.min(page, pages - 1)
  const rule = rules.find((r) => r.rule_id === selected?.rule_id)

  const hasActiveFilters = query || Object.values(filters).some(Boolean)

  return (
    <Stack gap="4">
      <Panel
        title="Findings"
        badge={
          <Badge size="sm" variant="subtle" colorPalette="gray" fontFamily="mono">
            {filtered.length} total
          </Badge>
        }
        actions={
          hasActiveFilters ? (
            <Button
              size="xs"
              variant="ghost"
              onClick={() => {
                setQuery("")
                setFilters({})
                setPage(0)
              }}
            >
              Reset filters
            </Button>
          ) : undefined
        }
      >
        {/* Search & Filter bar */}
        <Stack gap="3">
          <TextField
            label="Search findings"
            value={query}
            onChange={(v) => {
              setQuery(v)
              setPage(0)
            }}
            help="Filter by rule ID, title, file path, or error message"
          />

          <SimpleGrid columns={{ base: 2, sm: 3, md: 6 }} gap="2.5">
            {[
              ["module", "Module"],
              ["file_path", "File"],
              ["rule_id", "Rule"],
              ["group", "Group"],
              ["confidence", "Confidence"],
              ["status", "Status"],
            ].map(([key, label]) => (
              <SelectField
                key={key}
                label={label}
                value={filters[key] || ""}
                onChange={(v) => {
                  setFilters({ ...filters, [key]: v })
                  setPage(0)
                }}
                options={[
                  ["", key === "status" ? "Active findings" : "All " + label],
                  ...Array.from(new Set(findings.map((f) => String(value(f, key)))))
                    .sort()
                    .map((v) => [v, v.replaceAll("_", " ")] as [string, string]),
                ]}
              />
            ))}
          </SimpleGrid>
        </Stack>

        <Flex justify="space-between" align="center" pt="1" pb="1">
          <Text fontSize="xs" color="fg.muted">
            Showing <Text as="span" fontWeight="medium" color="fg.default">{filtered.length}</Text> findings
            {report.summary?.total_waived ? ` · ${report.summary.total_waived} waived` : ""}
          </Text>
          <Text fontSize="2xs" color="fg.muted">
            Page {current + 1} of {pages}
          </Text>
        </Flex>

        {!filtered.length ? (
          <Empty title="No matching findings">
            {hasActiveFilters
              ? "Try adjusting your search query or clearing active filters."
              : "No issues detected in the analyzed scope."}
          </Empty>
        ) : (
          <Table.ScrollArea
            overflowX="auto"
            borderWidth="1px"
            borderColor="border.subtle"
            rounded="md"
            bg="bg.panel"
          >
            <Table.Root size="sm" striped interactive minW="700px">
              <Table.Header bg="bg.subtle">
                <Table.Row>
                  {[
                    ["Impact", "w-24"],
                    ["Confidence", "w-24"],
                    ["Location", "w-64"],
                    ["Rule & finding", ""],
                    ["Fix policy", "w-28"],
                    ["", "w-16"],
                  ].map(([t, w]) => (
                    <Table.ColumnHeader
                      key={t}
                      className={w}
                      fontSize="2xs"
                      fontWeight="semibold"
                      textTransform="uppercase"
                      letterSpacing="wider"
                      color="fg.muted"
                      py="2"
                      px="3"
                      borderBottomWidth="1px"
                      borderColor="border.subtle"
                    >
                      {t}
                    </Table.ColumnHeader>
                  ))}
                </Table.Row>
              </Table.Header>
              <Table.Body>
                {filtered.slice(current * limit, (current + 1) * limit).map((f, i) => (
                  <Table.Row key={(f.fingerprint || "") + i} _hover={{ bg: "bg.subtle" }}>
                    <Table.Cell py="2" px="3" borderBottomWidth="1px" borderColor="border.subtle">
                      <Status value={f.impact} />
                    </Table.Cell>
                    <Table.Cell
                      py="2"
                      px="3"
                      fontSize="xs"
                      fontFamily="mono"
                      color="fg.muted"
                      borderBottomWidth="1px"
                      borderColor="border.subtle"
                    >
                      {f.confidence}
                    </Table.Cell>
                    <Table.Cell py="2" px="3" borderBottomWidth="1px" borderColor="border.subtle">
                      <Text fontSize="xs" fontWeight="medium" color="fg.default">
                        {moduleName(f)}
                      </Text>
                      <Text
                        fontFamily="mono"
                        color="fg.muted"
                        fontSize="2xs"
                        wordBreak="break-all"
                      >
                        {f.file_path}:{f.start_line}
                      </Text>
                    </Table.Cell>
                    <Table.Cell py="2" px="3" borderBottomWidth="1px" borderColor="border.subtle">
                      <Text fontSize="xs" fontWeight="semibold" color="fg.default" mb="0.5">
                        {f.title}
                      </Text>
                      <HStack gap="1.5">
                        <Code fontSize="2xs" px="1.5" py="0.5" rounded="sm" bg="bg.subtle">
                          {f.rule_id}
                        </Code>
                        {f.status === "waived" && (
                          <Badge size="sm" variant="outline" colorPalette="orange" fontSize="2xs">
                            waived
                          </Badge>
                        )}
                      </HStack>
                    </Table.Cell>
                    <Table.Cell py="2" px="3" borderBottomWidth="1px" borderColor="border.subtle">
                      <Badge
                        size="sm"
                        variant={f.fix_policy === "safe_auto" ? "solid" : "subtle"}
                        colorPalette={f.fix_policy === "safe_auto" ? "green" : "gray"}
                        fontSize="2xs"
                      >
                        {f.fix_policy}
                      </Badge>
                    </Table.Cell>
                    <Table.Cell
                      py="2"
                      px="3"
                      textAlign="right"
                      borderBottomWidth="1px"
                      borderColor="border.subtle"
                    >
                      <Button
                        size="xs"
                        variant="outline"
                        borderColor="border.default"
                        onClick={() => setSelected(f)}
                      >
                        Details
                      </Button>
                    </Table.Cell>
                  </Table.Row>
                ))}
              </Table.Body>
            </Table.Root>
          </Table.ScrollArea>
        )}

        {/* Pagination bar */}
        <Flex justify="space-between" align="center" pt="2">
          <Button
            size="xs"
            variant="outline"
            disabled={current === 0}
            onClick={() => setPage(current - 1)}
          >
            Previous
          </Button>
          <Text fontSize="xs" color="fg.muted">
            Page {current + 1} of {pages}
          </Text>
          <Button
            size="xs"
            variant="outline"
            disabled={current + 1 >= pages}
            onClick={() => setPage(current + 1)}
          >
            Next
          </Button>
        </Flex>
      </Panel>

      {/* Detail Drawer */}
      <Drawer.Root
        open={!!selected}
        onOpenChange={(e) => {
          if (!e.open) setSelected(undefined)
        }}
        size="lg"
      >
        <Portal>
          <Drawer.Backdrop />
          <Drawer.Positioner>
            <Drawer.Content bg="bg.panel" borderColor="border.default">
              <Drawer.Header
                borderBottomWidth="1px"
                borderColor="border.subtle"
                py="3.5"
                px="4.5"
              >
                <Stack gap="1.5">
                  <HStack gap="2">
                    <Status value={selected?.impact || ""} />
                    <Code fontSize="2xs">{selected?.rule_id}</Code>
                  </HStack>
                  <Drawer.Title fontSize="md" fontWeight="semibold" color="fg.default">
                    {selected?.title}
                  </Drawer.Title>
                </Stack>
              </Drawer.Header>
              <Drawer.Body py="4" px="4.5">
                <Stack gap="4.5">
                  {/* Badges strip */}
                  <Flex
                    p="2.5"
                    bg="bg.subtle"
                    rounded="md"
                    borderWidth="1px"
                    borderColor="border.subtle"
                    gap="3"
                    flexWrap="wrap"
                  >
                    <Box>
                      <Text fontSize="2xs" color="fg.muted">
                        Confidence
                      </Text>
                      <Text fontSize="xs" fontWeight="semibold" fontFamily="mono">
                        {selected?.confidence || "—"}
                      </Text>
                    </Box>
                    <Box>
                      <Text fontSize="2xs" color="fg.muted">
                        Fix Policy
                      </Text>
                      <Text fontSize="xs" fontWeight="semibold">
                        {selected?.fix_policy || "—"}
                      </Text>
                    </Box>
                    <Box>
                      <Text fontSize="2xs" color="fg.muted">
                        Fix Risk
                      </Text>
                      <Text fontSize="xs" fontWeight="semibold">
                        {selected?.fix_risk || "—"}
                      </Text>
                    </Box>
                    <Box>
                      <Text fontSize="2xs" color="fg.muted">
                        Scope
                      </Text>
                      <Text fontSize="xs" fontWeight="semibold">
                        {selected?.scope || "runtime"}
                      </Text>
                    </Box>
                  </Flex>

                  {/* Location block */}
                  <Box>
                    <Text fontSize="xs" fontWeight="semibold" color="fg.muted" mb="1">
                      Source Location
                    </Text>
                    <Box
                      p="2"
                      bg="bg.subtle"
                      borderWidth="1px"
                      borderColor="border.subtle"
                      rounded="sm"
                      fontFamily="mono"
                      fontSize="xs"
                      color="fg.default"
                      wordBreak="break-all"
                    >
                      {selected?.file_path}:{selected?.start_line}
                    </Box>
                  </Box>

                  {/* Message */}
                  <Box>
                    <Text fontSize="xs" fontWeight="semibold" color="fg.muted" mb="1">
                      Finding Description
                    </Text>
                    <Text fontSize="sm" color="fg.default" lineHeight="tall">
                      {selected?.message}
                    </Text>
                  </Box>

                  {/* Recommended Action */}
                  <Box>
                    <Heading size="xs" color="fg.default" mb="1.5">
                      Recommended Action
                    </Heading>
                    <Box
                      p="3"
                      bg="bg.subtle"
                      borderLeftWidth="3px"
                      borderColor="border.emphasized"
                      roundedRight="sm"
                    >
                      <Text fontSize="xs" color="fg.default" lineHeight="relaxed">
                        {rule?.suggestion || selected?.suggestion || "Review code manually."}
                      </Text>
                    </Box>
                  </Box>

                  {/* Why this rule exists */}
                  {(rule?.explanation || selected?.explanation) && (
                    <Box>
                      <Heading size="xs" color="fg.default" mb="1.5">
                        Why This Rule Exists
                      </Heading>
                      <Text fontSize="xs" color="fg.muted" lineHeight="relaxed">
                        {rule?.explanation || selected?.explanation}
                      </Text>
                    </Box>
                  )}

                  {/* Evidence */}
                  {selected?.evidence && (
                    <Box>
                      <Heading size="xs" color="fg.default" mb="1.5">
                        Evidence / AST Match
                      </Heading>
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
                        overflowWrap="anywhere"
                        maxH="64"
                        overflowY="auto"
                      >
                        {pretty(selected.evidence)}
                      </Box>
                    </Box>
                  )}

                  {/* Target context */}
                  {selected?.target_context && (
                    <Box>
                      <Heading size="xs" color="fg.default" mb="1.5">
                        Target Odoo Context
                      </Heading>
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
                        maxH="48"
                        overflowY="auto"
                      >
                        {pretty(selected.target_context)}
                      </Box>
                    </Box>
                  )}
                </Stack>
              </Drawer.Body>
              <Drawer.Footer
                borderTopWidth="1px"
                borderColor="border.subtle"
                py="2.5"
                px="4.5"
              >
                <Button size="xs" variant="outline" onClick={() => setSelected(undefined)}>
                  Close
                </Button>
              </Drawer.Footer>
            </Drawer.Content>
          </Drawer.Positioner>
        </Portal>
      </Drawer.Root>
    </Stack>
  )
}
