import { useState } from "react"
import { diffWordsWithSpace } from "diff"
import {
  Badge,
  Box,
  Flex,
  HStack,
  NativeSelect,
  Span,
  Stack,
  Table,
  Text,
} from "@chakra-ui/react"
import { type Data } from "./api"

export function diffRows(diff: string) {
  let oldLine = 0,
    newLine = 0
  return diff
    .split("\n")
    .filter((line, index, all) => index < all.length - 1 || line !== "")
    .map((line) => {
      const match = line.match(/^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@/)
      if (match) {
        oldLine = Number(match[1])
        newLine = Number(match[2])
        return { text: line, type: "header", old: "", next: "" }
      }
      if (line.startsWith("---") || line.startsWith("+++"))
        return { text: line, type: "header", old: "", next: "" }
      if (line.startsWith("-"))
        return { text: line, type: "removed", old: String(oldLine++), next: "" }
      if (line.startsWith("+"))
        return { text: line, type: "added", old: "", next: String(newLine++) }
      if (line.startsWith(" "))
        return { text: line, type: "context", old: String(oldLine++), next: String(newLine++) }
      return { text: line, type: "header", old: "", next: "" }
    })
}

function highlight(text: string, other: string | undefined, added: boolean) {
  if (!other) return text
  return diffWordsWithSpace(added ? other : text, added ? text : other)
    .filter((p) => (added ? !p.removed : !p.added))
    .map((part, i) => (
      <Span
        key={i}
        bg={
          (added ? part.added : part.removed)
            ? added
              ? "green.muted"
              : "red.muted"
            : undefined
        }
        fontWeight={(part.added || part.removed) ? "bold" : undefined}
      >
        {part.value}
      </Span>
    ))
}

export function DiffView({ items }: { items: Data[] }) {
  const [mode, setMode] = useState("unified")

  return (
    <Stack gap="4">
      <Flex justify="space-between" align="center" flexWrap="wrap" gap="2">
        <HStack gap="2">
          <Text fontSize="xs" fontWeight="semibold" textTransform="uppercase" letterSpacing="wider" color="fg.muted">
            Proposed Changes
          </Text>
          <Badge size="sm" variant="subtle" colorPalette="blue" fontFamily="mono">
            {items.length} {items.length === 1 ? "file" : "files"}
          </Badge>
        </HStack>
        <NativeSelect.Root size="sm" maxW="48">
          <NativeSelect.Field
            aria-label="Diff display"
            value={mode}
            onChange={(e) => setMode(e.target.value)}
            bg="bg.panel"
            borderColor="border.default"
            fontSize="xs"
          >
            <option value="unified">Unified diff</option>
            <option value="split">Side-by-side</option>
          </NativeSelect.Field>
          <NativeSelect.Indicator />
        </NativeSelect.Root>
      </Flex>

      {items.map((item) => {
        const rows = diffRows(item.diff)
        const addedCount = rows.filter((r) => r.type === "added").length
        const removedCount = rows.filter((r) => r.type === "removed").length

        const paired: { left?: (typeof rows)[number]; right?: (typeof rows)[number] }[] = []
        for (let i = 0; i < rows.length; i++) {
          const row = rows[i]
          if (row.type === "removed") {
            const removed = []
            while (i < rows.length && rows[i].type === "removed") removed.push(rows[i++])
            const added = []
            while (i < rows.length && rows[i].type === "added") added.push(rows[i++])
            i--
            for (let j = 0; j < Math.max(removed.length, added.length); j++)
              paired.push({ left: removed[j], right: added[j] })
          } else if (row.type === "added") {
            paired.push({ right: row })
          } else {
            paired.push({ left: row, right: row })
          }
        }

        return (
          <Box
            key={item.file_path}
            bg="bg.panel"
            borderWidth="1px"
            borderColor="border.default"
            rounded="md"
            overflow="hidden"
          >
            {/* File header bar */}
            <Flex
              justify="space-between"
              align="center"
              px="3.5"
              py="2"
              bg="bg.subtle"
              borderBottomWidth="1px"
              borderColor="border.subtle"
              flexWrap="wrap"
              gap="2"
            >
              <HStack gap="2.5" minW="0">
                <Text as="span" fontSize="xs" color="fg.muted">
                  📄
                </Text>
                <Text
                  fontFamily="mono"
                  fontSize="xs"
                  fontWeight="semibold"
                  color="fg.default"
                  wordBreak="break-all"
                >
                  {item.file_path}
                </Text>
                <HStack gap="1" fontSize="2xs" fontFamily="mono">
                  {addedCount > 0 && (
                    <Text color="green.600" fontWeight="bold">
                      +{addedCount}
                    </Text>
                  )}
                  {removedCount > 0 && (
                    <Text color="red.600" fontWeight="bold">
                      -{removedCount}
                    </Text>
                  )}
                </HStack>
              </HStack>

              <HStack gap="2">
                <Badge size="sm" variant="outline" fontFamily="mono" fontSize="2xs">
                  {item.original_digest?.slice(0, 12) || "sha256"}
                </Badge>
              </HStack>
            </Flex>

            {/* Diff content table */}
            <Table.ScrollArea overflowX="auto">
              <Table.Root size="sm" fontFamily="mono" fontSize="xs" borderCollapse="collapse">
                <Table.Body>
                  {mode === "unified"
                    ? paired.flatMap((pair, i) => {
                        const entries =
                          pair.left?.type === "context" || pair.left?.type === "header"
                            ? [pair.left]
                            : [pair.left, pair.right].filter(Boolean)
                        return entries.map((row, j) => {
                          if (!row) return null
                          const isHeader = row.type === "header"
                          const isRemoved = row.type === "removed"
                          const isAdded = row.type === "added"

                          const bg = isRemoved
                            ? "red.subtle"
                            : isAdded
                            ? "green.subtle"
                            : isHeader
                            ? "bg.subtle"
                            : "bg.panel"

                          return (
                            <Table.Row key={`${i}-${j}`} bg={bg}>
                              {/* Old line number */}
                              <Table.Cell
                                color="fg.muted"
                                w="12"
                                px="2"
                                py="0.5"
                                textAlign="right"
                                userSelect="none"
                                borderRightWidth="1px"
                                borderColor="border.subtle"
                                fontSize="2xs"
                              >
                                {row.old}
                              </Table.Cell>
                              {/* New line number */}
                              <Table.Cell
                                color="fg.muted"
                                w="12"
                                px="2"
                                py="0.5"
                                textAlign="right"
                                userSelect="none"
                                borderRightWidth="1px"
                                borderColor="border.subtle"
                                fontSize="2xs"
                              >
                                {row.next}
                              </Table.Cell>
                              {/* Gutter prefix */}
                              <Table.Cell
                                color={isRemoved ? "red.600" : isAdded ? "green.600" : "fg.muted"}
                                w="6"
                                px="1.5"
                                py="0.5"
                                textAlign="center"
                                userSelect="none"
                                fontWeight="bold"
                              >
                                {isRemoved ? "-" : isAdded ? "+" : isHeader ? "@@" : " "}
                              </Table.Cell>
                              {/* Code line content */}
                              <Table.Cell
                                whiteSpace="pre"
                                px="2"
                                py="0.5"
                                color={
                                  isHeader
                                    ? "fg.muted"
                                    : isRemoved
                                    ? "fg.default"
                                    : isAdded
                                    ? "fg.default"
                                    : "fg.default"
                                }
                              >
                                {isRemoved || isAdded ? (
                                  <>
                                    {highlight(
                                      row.text.slice(1),
                                      (isAdded ? pair.left : pair.right)?.text.slice(1),
                                      isAdded,
                                    )}
                                  </>
                                ) : (
                                  row.text
                                )}
                              </Table.Cell>
                            </Table.Row>
                          )
                        })
                      })
                    : paired.map((pair, i) => (
                        <Table.Row key={i}>
                          {(["left", "right"] as const).map((side) => {
                            const row = pair[side]
                            const other = pair[side === "left" ? "right" : "left"]
                            const isRemoved = row?.type === "removed"
                            const isAdded = row?.type === "added"
                            const isHeader = row?.type === "header"
                            const bg = isRemoved
                              ? "red.subtle"
                              : isAdded
                              ? "green.subtle"
                              : isHeader
                              ? "bg.subtle"
                              : "bg.panel"

                            return (
                              <Table.Cell
                                key={side}
                                bg={bg}
                                verticalAlign="top"
                                whiteSpace="pre"
                                px="2"
                                py="0.5"
                                w="50%"
                                borderRightWidth={side === "left" ? "1px" : "0"}
                                borderColor="border.subtle"
                              >
                                <Span
                                  color="fg.muted"
                                  mr="3"
                                  display="inline-block"
                                  w="8"
                                  textAlign="right"
                                  userSelect="none"
                                  fontSize="2xs"
                                >
                                  {side === "left" ? row?.old : row?.next}
                                </Span>
                                {row && (isRemoved || isAdded ? (
                                  <>
                                    <Text
                                      as="span"
                                      fontWeight="bold"
                                      color={isRemoved ? "red.600" : "green.600"}
                                      mr="1.5"
                                    >
                                      {row.text[0]}
                                    </Text>
                                    {highlight(row.text.slice(1), other?.text.slice(1), side === "right")}
                                  </>
                                ) : (
                                  row.text
                                ))}
                              </Table.Cell>
                            )
                          })}
                        </Table.Row>
                      ))}
                </Table.Body>
              </Table.Root>
            </Table.ScrollArea>

            {/* Footer metadata */}
            <Flex
              px="3.5"
              py="1.5"
              bg="bg.subtle"
              borderTopWidth="1px"
              borderColor="border.subtle"
              justify="space-between"
              align="center"
            >
              <Text fontSize="2xs" color="fg.muted">
                Source fingerprint at preview time:{" "}
                <Text as="span" fontFamily="mono" color="fg.default">
                  {item.original_digest}
                </Text>
              </Text>
            </Flex>
          </Box>
        )
      })}
    </Stack>
  )
}
