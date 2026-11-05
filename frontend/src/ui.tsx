import { useState, type ReactNode } from "react"
import {
  Badge,
  Box,
  Button,
  Dialog,
  Field,
  Flex,
  Heading,
  HStack,
  Input,
  NativeSelect,
  Portal,
  Stack,
  Table,
  Text,
  Textarea,
} from "@chakra-ui/react"
import { api, type Data } from "./api"

export function Panel({
  title,
  subtitle,
  children,
  actions,
  badge,
  compact = false,
}: {
  title?: string
  subtitle?: string
  children: ReactNode
  actions?: ReactNode
  badge?: ReactNode
  compact?: boolean
}) {
  return (
    <Box
      bg="bg.panel"
      borderWidth="1px"
      borderColor="border.default"
      rounded="md"
      overflow="hidden"
    >
      {title && (
        <Flex
          justify="space-between"
          align="center"
          px={compact ? "3.5" : "4.5"}
          py={compact ? "2" : "3"}
          borderBottomWidth="1px"
          borderColor="border.subtle"
          bg="bg.subtle"
          gap="3"
          flexWrap="wrap"
        >
          <HStack gap="2.5" minW="0">
            <Heading
              size="sm"
              fontWeight="semibold"
              letterSpacing="-0.01em"
              color="fg.default"
              lineHeight="short"
            >
              {title}
            </Heading>
            {badge}
            {subtitle && (
              <Text fontSize="xs" color="fg.muted" display={{ base: "none", sm: "inline" }}>
                · {subtitle}
              </Text>
            )}
          </HStack>
          {actions && <HStack gap="2">{actions}</HStack>}
        </Flex>
      )}
      <Box p={compact ? "3.5" : "4.5"}>
        <Stack gap={compact ? "3" : "4"}>{children}</Stack>
      </Box>
    </Box>
  )
}

export function StatTile({
  label,
  value,
  status = "neutral",
  subtext,
  onClick,
}: {
  label: string
  value: ReactNode
  status?: "neutral" | "danger" | "warning" | "success" | "info"
  subtext?: string
  onClick?: () => void
}) {
  const dotColor =
    status === "danger"
      ? "red.500"
      : status === "warning"
      ? "orange.500"
      : status === "success"
      ? "green.500"
      : status === "info"
      ? "blue.500"
      : "gray.400"

  const borderColor =
    status === "danger"
      ? "red.muted"
      : status === "warning"
      ? "orange.muted"
      : status === "success"
      ? "green.muted"
      : "border.default"

  return (
    <Box
      as={onClick ? "button" : "div"}
      onClick={onClick}
      textAlign="left"
      w="full"
      p="3.5"
      bg="bg.panel"
      borderWidth="1px"
      borderColor={borderColor}
      rounded="md"
      _hover={onClick ? { borderColor: "border.emphasized", bg: "bg.subtle" } : undefined}
      transition="border-color 0.15s, background-color 0.15s"
    >
      <HStack justify="space-between" mb="1.5">
        <Text
          fontSize="xs"
          fontWeight="medium"
          color="fg.muted"
        >
          {label}
        </Text>
        <Box w="2" h="2" rounded="full" bg={dotColor} />
      </HStack>
      <Text
        fontSize="2xl"
        fontWeight="semibold"
        letterSpacing="-0.02em"
        color="fg.default"
        lineHeight="none"
      >
        {value}
      </Text>
      {subtext && (
        <Text fontSize="2xs" color="fg.muted" mt="1.5">
          {subtext}
        </Text>
      )}
    </Box>
  )
}

export function Status({ value }: { value: string }) {
  const normalized = value.toLowerCase()
  const isSuccess = ["completed", "applied", "passed"].includes(normalized)
  const isDanger = ["failed", "error", "blocker", "interrupted"].includes(normalized)
  const isWarning = ["queued", "running", "manual", "waived"].includes(normalized)

  const palette = isSuccess ? "green" : isDanger ? "red" : isWarning ? "orange" : "gray"
  const dotColor = isSuccess
    ? "green.500"
    : isDanger
    ? "red.500"
    : isWarning
    ? "orange.500"
    : "gray.400"

  const isLive = ["running", "queued"].includes(normalized)

  return (
    <Badge
      colorPalette={palette}
      variant="subtle"
      size="sm"
      px="2"
      py="0.5"
      rounded="sm"
      fontFamily="mono"
      fontSize="2xs"
      fontWeight="medium"
      display="inline-flex"
      alignItems="center"
      gap="1.5"
    >
      <Box
        as="span"
        w="1.5"
        h="1.5"
        rounded="full"
        bg={dotColor}
        opacity={isLive ? 0.8 : 1}
      />
      {value.replaceAll("_", " ")}
    </Badge>
  )
}

export function Empty({
  title,
  children,
  action,
}: {
  title?: string
  children: ReactNode
  action?: ReactNode
}) {
  return (
    <Box
      py="8"
      px="6"
      textAlign="center"
      bg="bg.subtle"
      borderWidth="1px"
      borderColor="border.subtle"
      rounded="md"
    >
      <Stack gap="2" maxW="md" mx="auto" align="center">
        {title && (
          <Heading size="xs" fontWeight="semibold" color="fg.default">
            {title}
          </Heading>
        )}
        <Text fontSize="sm" color="fg.muted">
          {children}
        </Text>
        {action && <Box pt="2">{action}</Box>}
      </Stack>
    </Box>
  )
}

export function TextField({
  label,
  value,
  onChange,
  help,
  multiline = false,
  type = "text",
}: {
  label: string
  value: string
  onChange: (v: string) => void
  help?: string
  multiline?: boolean
  type?: string
}) {
  return (
    <Field.Root gap="1.5">
      <Field.Label fontSize="xs" fontWeight="medium" color="fg.default">
        {label}
      </Field.Label>
      {multiline ? (
        <Textarea
          size="sm"
          fontSize="xs"
          fontFamily="mono"
          value={value}
          onChange={(e) => onChange(e.target.value)}
          rows={3}
          bg="bg.panel"
          borderColor="border.default"
          _focus={{ borderColor: "blue.500" }}
        />
      ) : (
        <Input
          size="sm"
          fontSize="xs"
          type={type}
          value={value}
          onChange={(e) => onChange(e.target.value)}
          bg="bg.panel"
          borderColor="border.default"
          _focus={{ borderColor: "blue.500" }}
        />
      )}
      {help && (
        <Field.HelperText fontSize="2xs" color="fg.muted">
          {help}
        </Field.HelperText>
      )}
    </Field.Root>
  )
}

export function SelectField({
  label,
  value,
  onChange,
  options,
}: {
  label: string
  value: string
  onChange: (v: string) => void
  options: [string, string][]
}) {
  return (
    <Field.Root gap="1.5">
      <Field.Label fontSize="xs" fontWeight="medium" color="fg.default">
        {label}
      </Field.Label>
      <NativeSelect.Root size="sm">
        <NativeSelect.Field
          fontSize="xs"
          value={value}
          onChange={(e) => onChange(e.target.value)}
          aria-label={label}
          bg="bg.panel"
          borderColor="border.default"
        >
          {options.map(([v, l]) => (
            <option key={v} value={v}>
              {l}
            </option>
          ))}
        </NativeSelect.Field>
        <NativeSelect.Indicator />
      </NativeSelect.Root>
    </Field.Root>
  )
}

export function DataTable({
  rows,
  columns,
}: {
  rows: Data[]
  columns: [string, string][]
}) {
  return (
    <Table.ScrollArea
      overflowX="auto"
      borderWidth="1px"
      borderColor="border.subtle"
      rounded="md"
      bg="bg.panel"
    >
      <Table.Root size="sm" striped interactive minW="600px">
        <Table.Header bg="bg.subtle">
          <Table.Row>
            {columns.map(([key, label]) => (
              <Table.ColumnHeader
                key={key}
                fontSize="xs"
                fontWeight="medium"
                color="fg.muted"
                py="2"
                px="3"
                borderBottomWidth="1px"
                borderColor="border.subtle"
              >
                {label}
              </Table.ColumnHeader>
            ))}
          </Table.Row>
        </Table.Header>
        <Table.Body>
          {rows.map((row, index) => (
            <Table.Row key={index} _hover={{ bg: "bg.subtle" }}>
              {columns.map(([key]) => (
                <Table.Cell
                  key={key}
                  fontSize="xs"
                  py="2"
                  px="3"
                  borderBottomWidth="1px"
                  borderColor="border.subtle"
                  whiteSpace="pre-wrap"
                >
                  {typeof row[key] === "object" ? JSON.stringify(row[key]) : String(row[key] ?? "—")}
                </Table.Cell>
              ))}
            </Table.Row>
          ))}
        </Table.Body>
      </Table.Root>
    </Table.ScrollArea>
  )
}

export function PathField({
  pid,
  label,
  value,
  onChange,
  help,
}: {
  pid?: string
  label: string
  value: string
  onChange: (v: string) => void
  help?: string
}) {
  const [open, setOpen] = useState(false)
  const [folder, setFolder] = useState<Data>()
  const [error, setError] = useState("")

  async function handleBrowse() {
    try {
      const res = await api<{ path: string | null }>("/pick-folder")
      if (res && res.path) {
        onChange(res.path)
        return
      }
    } catch {}
    setOpen(true)
    void browse(value)
  }

  async function browse(path: string) {
    try {
      const url = pid
        ? `/projects/${pid}/browse?path=${encodeURIComponent(path)}`
        : `/browse?path=${encodeURIComponent(path)}`
      setFolder(await api(url))
      setError("")
    } catch (e) {
      setError(String(e))
    }
  }

  return (
    <Field.Root gap="1.5">
      <Field.Label fontSize="xs" fontWeight="medium" color="fg.default">
        {label}
      </Field.Label>
      <Flex gap="2" align="center">
        <Input
          size="sm"
          fontSize="xs"
          value={value}
          onChange={(e) => onChange(e.target.value)}
          placeholder="Select folder with Browse…"
          bg="bg.panel"
          borderColor="border.default"
          flex="1"
          aria-label={label}
        />
        <Button
          size="sm"
          variant="outline"
          borderColor="border.default"
          onClick={() => void handleBrowse()}
          flexShrink={0}
        >
          Browse…
        </Button>
      </Flex>
      {help && (
        <Field.HelperText fontSize="2xs" color="fg.muted">
          {help}
        </Field.HelperText>
      )}
      <Dialog.Root open={open} onOpenChange={(e) => setOpen(e.open)} size="lg">
        <Portal>
          <Dialog.Backdrop />
          <Dialog.Positioner>
            <Dialog.Content bg="bg.panel" borderColor="border.default">
              <Dialog.Header borderBottomWidth="1px" borderColor="border.subtle" py="3" px="4">
                <Dialog.Title fontSize="sm" fontWeight="semibold">
                  Browse local file system
                </Dialog.Title>
              </Dialog.Header>
              <Dialog.Body py="3" px="4">
                <Stack gap="3">
                  {error && (
                    <Text fontSize="xs" color="fg.error">
                      {error}
                    </Text>
                  )}
                  <Box
                    p="2"
                    bg="bg.subtle"
                    borderWidth="1px"
                    borderColor="border.subtle"
                    rounded="sm"
                    fontFamily="mono"
                    fontSize="xs"
                    wordBreak="break-all"
                  >
                    {folder?.path || "—"}
                  </Box>
                  <HStack justify="space-between">
                    <Button
                      size="xs"
                      disabled={!folder?.parent}
                      variant="outline"
                      onClick={() => void browse(folder?.parent)}
                    >
                      ↑ Parent folder
                    </Button>
                    <Button
                      size="xs"
                      colorPalette="blue"
                      onClick={() => {
                        onChange(folder?.path)
                        setOpen(false)
                      }}
                      disabled={!folder}
                    >
                      Select this folder
                    </Button>
                  </HStack>
                  <Stack
                    maxH="80"
                    overflowY="auto"
                    borderWidth="1px"
                    borderColor="border.subtle"
                    rounded="sm"
                    p="1"
                    bg="bg.subtle"
                    gap="0.5"
                  >
                    {folder?.entries?.map((entry: Data) => (
                      <Button
                        key={entry.path}
                        size="xs"
                        variant="ghost"
                        justifyContent="start"
                        fontFamily={entry.directory ? undefined : "mono"}
                        fontSize="xs"
                        px="2"
                        py="1.5"
                        h="auto"
                        onClick={() => {
                          if (entry.directory) void browse(entry.path)
                          else {
                            onChange(entry.path)
                            setOpen(false)
                          }
                        }}
                      >
                        <Text as="span" color="fg.muted" mr="1.5" fontSize="2xs">
                          {entry.directory ? "📁" : "📄"}
                        </Text>
                        <Text as="span" truncate>
                          {entry.name}
                        </Text>
                      </Button>
                    ))}
                  </Stack>
                </Stack>
              </Dialog.Body>
              <Dialog.Footer borderTopWidth="1px" borderColor="border.subtle" py="2.5" px="4">
                <Button size="xs" variant="outline" onClick={() => setOpen(false)}>
                  Cancel
                </Button>
              </Dialog.Footer>
            </Dialog.Content>
          </Dialog.Positioner>
        </Portal>
      </Dialog.Root>
    </Field.Root>
  )
}
