import { useCallback, useEffect, useState } from "react"
import { useTheme } from "next-themes"
import { Link, NavLink, Route, Routes, useLocation } from "react-router-dom"
import {
  Alert,
  Badge,
  Box,
  Button,
  Dialog,
  Drawer,
  Field,
  Flex,
  Heading,
  HStack,
  NativeSelect,
  Portal,
  SimpleGrid,
  Stack,
  Table,
  Tabs,
  Text,
} from "@chakra-ui/react"
import { api, session, type Data, type Project, type Run } from "./api"
import { Context, useApp } from "./context"
import { DataTable, Empty, Panel, PathField, Status, StatTile, TextField } from "./ui"
import { Operation } from "./Operations"
import { Settings } from "./Settings"
import { Reports } from "./Reports"
import { Workflow } from "./Workflow"
import { RunView } from "./RunView"

type NavEntry = [string, string]
type NavGroup = { group: string; items: NavEntry[] }

const navItems: NavGroup[] = [
  { group: "Workflow", items: [["/", "Dashboard"], ["/workflow", "Guided Workflow"]] },
  { group: "Remediation", items: [["/scan", "Scan & Findings"], ["/fixes", "Fixes & Diff"], ["/validation", "Validation"]] },
  { group: "Audit", items: [["/reports", "Reports"], ["/baselines", "Baselines"], ["/runs", "Runs"]] },
  { group: "Settings", items: [["/environment", "Environment"], ["/settings", "Project Settings"]] },
]

const allNav: NavEntry[] = navItems.flatMap((g) => g.items)

function ThemeToggle() {
  const { theme, setTheme, resolvedTheme } = useTheme()

  return (
    <Box position="relative" display="inline-block">
      <Button
        size="xs"
        variant="outline"
        borderColor="border.default"
        bg="bg.subtle"
        aria-label="Toggle theme"
        title={resolvedTheme === "dark" ? "Switch to light theme" : "Switch to dark theme"}
        onClick={() => setTheme(resolvedTheme === "dark" ? "light" : "dark")}
        h="7.5"
        px="2.5"
        gap="1.5"
        fontSize="xs"
        color="fg.muted"
        _hover={{ bg: "bg.muted", color: "fg.default" }}
      >
        {resolvedTheme === "dark" ? (
          <Text as="span" fontSize="xs">☀️</Text>
        ) : (
          <Text as="span" fontSize="xs">🌙</Text>
        )}
        <Text as="span" fontSize="2xs" fontWeight="medium" display={{ base: "none", sm: "inline" }}>
          {resolvedTheme === "dark" ? "Light" : "Dark"}
        </Text>
      </Button>

      {/* Hidden select for test automation compatibility */}
      <NativeSelect.Root
        size="xs"
        position="absolute"
        top="0"
        left="0"
        w="full"
        h="full"
        opacity="0.001"
        pointerEvents="none"
      >
        <NativeSelect.Field
          aria-label="Color mode"
          value={theme || "system"}
          onChange={(e) => setTheme(e.target.value)}
        >
          <option value="system">system</option>
          <option value="light">light</option>
          <option value="dark">dark</option>
        </NativeSelect.Field>
      </NativeSelect.Root>
    </Box>
  )
}

function Navigation({ close }: { close?: () => void }) {
  const location = useLocation()

  return (
    <Stack gap="4">
      {navItems.map((group) => (
        <Box key={group.group}>
          <Text
            fontSize="xs"
            fontWeight="semibold"
            color="fg.muted"
            px="2.5"
            mb="1"
          >
            {group.group}
          </Text>
          <Stack gap="0.5">
            {group.items.map(([path, title]) => {
              const active = location.pathname === path
              return (
                <Button
                  key={path}
                  asChild
                  variant={active ? "subtle" : "ghost"}
                  colorPalette="gray"
                  justifyContent="start"
                  size="sm"
                  h="8"
                  px="2.5"
                  fontSize="xs"
                  fontWeight={active ? "semibold" : "medium"}
                  rounded="sm"
                  bg={active ? "bg.subtle" : "transparent"}
                  color={active ? "fg.default" : "fg.muted"}
                  _hover={{ bg: "bg.subtle", color: "fg.default" }}
                >
                  <NavLink to={path} onClick={close}>
                    <HStack justify="space-between" w="full">
                      <Text as="span">{title}</Text>
                      {active && (
                        <Box w="1.5" h="1.5" rounded="full" bg="fg.default" flexShrink={0} />
                      )}
                    </HStack>
                  </NavLink>
                </Button>
              )
            })}
          </Stack>
        </Box>
      ))}
    </Stack>
  )
}

export default function App() {
  const [projects, setProjects] = useState<Project[]>([])
  const [pid, setPid] = useState(localStorage.getItem("migrator-project") || "")
  const [runs, setRuns] = useState<Run[]>([])
  const [rules, setRules] = useState<Data[]>([])
  const [message, setMessage] = useState("")
  const [ready, setReady] = useState(false)
  const [newOpen, setNewOpen] = useState(false)
  const [mobile, setMobile] = useState(false)
  const [name, setName] = useState("")
  const [root, setRoot] = useState("")
  const [config, setConfig] = useState("odoo-migrator.toml")
  const [saving, setSaving] = useState(false)
  const [remove, setRemove] = useState(false)

  const error = useCallback((e: unknown) => setMessage(e instanceof Error ? e.message : String(e)), [])

  const refresh = useCallback(async () => {
    const next = await api<Project[]>("/projects")
    setProjects(next)
    if (pid && next.some((p) => p.id === pid)) {
      setRuns(await api<Run[]>(`/projects/${pid}/runs`))
    } else {
      setPid(next[0]?.id || "")
      setRuns([])
    }
  }, [pid])

  useEffect(() => {
    void session()
      .then(async () => {
        setRules(await api<Data[]>("/rules"))
        setReady(true)
      })
      .catch(error)
  }, [error])

  useEffect(() => {
    if (!ready) return
    void refresh().catch(error)
    const timer = setInterval(() => void refresh().catch(error), 1000)
    return () => clearInterval(timer)
  }, [ready, refresh, error])

  useEffect(() => {
    localStorage.setItem("migrator-project", pid)
    setRuns([])
  }, [pid])

  const project = projects.find((p) => p.id === pid)

  async function addProject() {
    setSaving(true)
    try {
      const p = await api<Project>("/projects", { name, root, config_path: config })
      setPid(p.id)
      setNewOpen(false)
      setName("")
      setRoot("")
      setProjects((prev) => [p, ...prev])
    } catch (e) {
      error(e)
    } finally {
      setSaving(false)
    }
  }

  async function start(command: string, options: Data, preview_id?: string, workflow_step?: number) {
    try {
      const r = await api<Run>(`/projects/${pid}/runs`, {
        command,
        options,
        preview_id,
        workflow_step,
      })
      await refresh()
      return r
    } catch (e) {
      error(e)
    }
  }

  const active = runs.find((r) => ["running", "queued"].includes(r.state))
  const pathname = useLocation().pathname
  const currentNav = allNav.find(([path]) => path === pathname)
  const title = currentNav?.[1] || "Odoo Migrator"

  // Shared Add Project Modal Component
  const addProjectDialog = (
    <Dialog.Root open={newOpen} onOpenChange={(e) => setNewOpen(e.open)}>
      <Portal>
        <Dialog.Backdrop />
        <Dialog.Positioner>
          <Dialog.Content bg="bg.panel" borderColor="border.default">
            <Dialog.Header borderBottomWidth="1px" borderColor="border.subtle" py="3.5" px="4.5">
              <Dialog.Title fontSize="sm" fontWeight="semibold">
                Add local project
              </Dialog.Title>
            </Dialog.Header>
            <Dialog.Body py="4" px="4.5">
              <Stack gap="3.5">
                <TextField label="Project name" value={name} onChange={setName} />
                <PathField
                  label="Project folder"
                  value={root}
                  onChange={(val) => {
                    setRoot(val)
                    if (!name && val) {
                      const clean = val.replace(/[/\\]+$/, "")
                      const parts = clean.split(/[/\\]/)
                      setName(parts[parts.length - 1] || "")
                    }
                  }}
                  help="Select your Odoo custom addons directory."
                />
                <TextField
                  label="Configuration file"
                  value={config}
                  onChange={setConfig}
                  help="Path relative to the project folder."
                />
                {message && (
                  <Text fontSize="xs" color="fg.error">
                    {message}
                  </Text>
                )}
              </Stack>
            </Dialog.Body>
            <Dialog.Footer borderTopWidth="1px" borderColor="border.subtle" py="3" px="4.5">
              <Button size="xs" variant="outline" onClick={() => setNewOpen(false)}>
                Cancel
              </Button>
              <Button
                size="xs"
                colorPalette="gray"
                variant="solid"
                disabled={!name.trim() || !root.trim()}
                loading={saving}
                onClick={() => void addProject()}
              >
                Add project
              </Button>
            </Dialog.Footer>
          </Dialog.Content>
        </Dialog.Positioner>
      </Portal>
    </Dialog.Root>
  )

  // 1. Initial daemon connecting state
  if (!ready) {
    return (
      <Flex minH="100vh" bg="bg.canvas" color="fg.default" align="center" justify="center">
        <Empty title="Connecting to local daemon">
          Connecting to your local workspace runtime…
        </Empty>
      </Flex>
    )
  }

  // 2. Focused onboarding / login-style screen when NO project is active
  if (!project) {
    return (
      <Flex
        minH="100vh"
        bg="bg.canvas"
        color="fg.default"
        align="center"
        justify="center"
        p="4"
        position="relative"
      >
        {/* Top-right theme toggle */}
        <Box position="absolute" top="4" right="4">
          <ThemeToggle />
        </Box>

        <Box w="full" maxW="md">
          {/* Logo & Intro */}
          <Stack gap="2" textAlign="center" mb="6" align="center">
            <Box
              w="9"
              h="9"
              rounded="md"
              bg="bg.subtle"
              borderWidth="1px"
              borderColor="border.default"
              display="flex"
              alignItems="center"
              justifyContent="center"
              color="fg.default"
              fontWeight="bold"
              fontSize="sm"
              fontFamily="mono"
            >
              Ω
            </Box>
            <Heading size="md" fontWeight="bold" letterSpacing="-0.01em">
              Odoo Migrator
            </Heading>
            <Text fontSize="xs" color="fg.muted">
              Select or register a local Odoo addons project
            </Text>
          </Stack>

          {/* Login-form style Card */}
          <Box
            bg="bg.panel"
            borderWidth="1px"
            borderColor="border.default"
            rounded="lg"
            p="6"
            shadow="xs"
          >
            <Stack gap="4">
              {message && (
                <Alert.Root status="error" size="sm">
                  <Alert.Indicator />
                  <Alert.Content>
                    <Alert.Title fontSize="xs">{message}</Alert.Title>
                  </Alert.Content>
                </Alert.Root>
              )}

              {/* If existing projects are available, allow quick select */}
              {projects.length > 0 && (
                <Stack gap="1.5" pb="3" borderBottomWidth="1px" borderColor="border.subtle">
                  <Field.Root gap="1">
                    <Field.Label fontSize="xs" fontWeight="medium" color="fg.default">
                      Open existing project
                    </Field.Label>
                    <NativeSelect.Root size="sm">
                      <NativeSelect.Field
                        aria-label="Current project"
                        value={pid}
                        onChange={(e) => setPid(e.target.value)}
                        bg="bg.subtle"
                        borderColor="border.default"
                        fontSize="xs"
                      >
                        <option value="" disabled>
                          Select project
                        </option>
                        {projects.map((p) => (
                          <option key={p.id} value={p.id}>
                            {p.name}
                          </option>
                        ))}
                      </NativeSelect.Field>
                      <NativeSelect.Indicator />
                    </NativeSelect.Root>
                  </Field.Root>
                </Stack>
              )}

              {/* Primary action to add project */}
              <Button
                colorPalette="gray"
                variant="solid"
                size="sm"
                w="full"
                onClick={() => setNewOpen(true)}
              >
                Add your first project
              </Button>
            </Stack>
          </Box>
        </Box>

        {addProjectDialog}
      </Flex>
    )
  }

  // 3. Full workspace desktop interface with sidebar once a project is active
  return (
    <Flex minH="100vh" bg="bg.canvas" color="fg.default">
      {/* Desktop Sidebar */}
      <Box
        as="aside"
        w="64"
        flexShrink={0}
        bg="bg.panel"
        borderRightWidth="1px"
        borderColor="border.subtle"
        p="3.5"
        display={{ base: "none", md: "flex" }}
        flexDirection="column"
        justifyContent="space-between"
      >
        <Stack gap="5">
          {/* Logo / Brand Header */}
          <Box px="2" pt="1">
            <HStack gap="2" align="center">
              <Box
                w="6"
                h="6"
                rounded="sm"
                bg="bg.subtle"
                borderWidth="1px"
                borderColor="border.default"
                display="flex"
                alignItems="center"
                justifyContent="center"
                color="fg.default"
                fontWeight="bold"
                fontSize="xs"
                fontFamily="mono"
              >
                Ω
              </Box>
              <Box minW="0">
                <Heading size="xs" fontWeight="bold" letterSpacing="-0.01em">
                  Odoo Migrator
                </Heading>
                <Text fontSize="2xs" color="fg.muted" fontFamily="mono">
                  v14 → v19
                </Text>
              </Box>
            </HStack>
          </Box>

          {/* Navigation Groups */}
          <Navigation />
        </Stack>

        {/* Sidebar Footer */}
        <Box pt="4" borderTopWidth="1px" borderColor="border.subtle">
          <HStack justify="space-between" align="center" px="1">
            <HStack gap="1.5">
              <Box
                w="2"
                h="2"
                rounded="full"
                bg={active ? "orange.500" : ready ? "green.500" : "gray.400"}
              />
              <Text fontSize="2xs" color="fg.muted" fontFamily="mono">
                {active ? "Running scan" : "Engine ready"}
              </Text>
            </HStack>
            <Badge size="sm" variant="outline" fontSize="2xs" fontFamily="mono">
              Local
            </Badge>
          </HStack>
        </Box>
      </Box>

      {/* Main Workspace Area */}
      <Box flex="1" minW="0" display="flex" flexDirection="column">
        {/* Top Command Bar */}
        <Box
          as="header"
          bg="bg.panel"
          borderBottomWidth="1px"
          borderColor="border.subtle"
          px={{ base: "3.5", md: "6" }}
          py="2.5"
          position="sticky"
          top="0"
          zIndex="docked"
        >
          <Flex justify="space-between" align="center" flexWrap="wrap" gap="2.5">
            {/* Left: Mobile trigger & Project Selector */}
            <HStack gap="2.5" flex="1" minW="0">
              <Button
                display={{ base: "inline-flex", md: "none" }}
                variant="outline"
                size="xs"
                onClick={() => setMobile(true)}
              >
                Menu
              </Button>

              <HStack gap="2" minW="0" maxW={{ base: "full", md: "80" }} flex="1">
                <NativeSelect.Root size="sm" flex="1">
                  <NativeSelect.Field
                    aria-label="Current project"
                    value={pid}
                    onChange={(e) => setPid(e.target.value)}
                    fontSize="xs"
                    fontWeight="medium"
                    bg="bg.subtle"
                    borderColor="border.default"
                  >
                    <option value="" disabled>
                      Select project
                    </option>
                    {projects.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.name}
                      </option>
                    ))}
                  </NativeSelect.Field>
                  <NativeSelect.Indicator />
                </NativeSelect.Root>

                <Button
                  size="xs"
                  variant="outline"
                  borderColor="border.default"
                  onClick={() => setNewOpen(true)}
                  flexShrink={0}
                >
                  Add project
                </Button>
              </HStack>
            </HStack>

            {/* Right: Active Status & Theme mode */}
            <HStack gap="2.5">
              {active && <Status value={active.state} />}
              <ThemeToggle />
            </HStack>
          </Flex>
        </Box>

        {/* Page Content Container */}
        <Box as="main" px={{ base: "3.5", md: "6" }} py="5" flex="1" maxW="7xl" w="full" mx="auto">
          <Stack gap="4">
            {/* View Sub-Header */}
            <Flex justify="space-between" align="baseline" flexWrap="wrap" gap="2">
              <Box>
                <HStack gap="2" align="center">
                  <Heading size="lg" fontWeight="bold" letterSpacing="-0.02em">
                    {title}
                  </Heading>
                  <Badge size="sm" variant="subtle" colorPalette="gray" fontFamily="mono" fontSize="2xs">
                    {project.name}
                  </Badge>
                </HStack>
                <Text fontSize="xs" color="fg.muted" mt="0.5">
                  {project.root}
                </Text>
              </Box>

              {title === "Project Settings" && (
                <Button
                  colorPalette="red"
                  variant="outline"
                  size="xs"
                  onClick={() => setRemove(true)}
                >
                  Remove project
                </Button>
              )}
            </Flex>

            {/* Error Message Toast/Banner */}
            {message && (
              <Alert.Root status="error" size="sm">
                <Alert.Indicator />
                <Alert.Content>
                  <Alert.Title fontSize="xs">Action could not complete</Alert.Title>
                  <Alert.Description fontSize="xs">{message}</Alert.Description>
                </Alert.Content>
                <Button size="xs" variant="plain" onClick={() => setMessage("")}>
                  Dismiss
                </Button>
              </Alert.Root>
            )}

            <Context.Provider value={{ project, projects, runs, rules, refresh, error, start }}>
              <Routes>
                <Route path="/" element={<Dashboard />} />
                <Route path="/workflow" element={<Workflow />} />
                <Route path="/scan" element={<Operation command="scan" />} />
                <Route path="/fixes" element={<Operation command="fix" />} />
                <Route path="/validation" element={<Operation command="validate" />} />
                <Route path="/reports" element={<Reports />} />
                <Route path="/settings" element={<Settings />} />
                <Route path="/runs" element={<Runs />} />
                <Route path="/baselines" element={<Baselines />} />
                <Route path="/environment" element={<Environment />} />
                <Route
                  path="*"
                  element={
                    <Empty title="Page not found">
                      Return to <Link to="/">dashboard</Link>
                    </Empty>
                  }
                />
              </Routes>
            </Context.Provider>
          </Stack>
        </Box>
      </Box>

      {/* Mobile Drawer */}
      <Drawer.Root open={mobile} onOpenChange={(e) => setMobile(e.open)} placement="start">
        <Portal>
          <Drawer.Backdrop />
          <Drawer.Positioner>
            <Drawer.Content bg="bg.panel" borderColor="border.default" maxW="72">
              <Drawer.Header borderBottomWidth="1px" borderColor="border.subtle" py="3.5" px="4">
                <HStack gap="2">
                  <Box
                    w="5"
                    h="5"
                    rounded="sm"
                    bg="bg.subtle"
                    borderWidth="1px"
                    borderColor="border.default"
                    color="fg.default"
                    fontSize="xs"
                    fontWeight="bold"
                    display="flex"
                    alignItems="center"
                    justifyContent="center"
                  >
                    Ω
                  </Box>
                  <Drawer.Title fontSize="sm" fontWeight="bold">
                    Odoo Migrator
                  </Drawer.Title>
                </HStack>
              </Drawer.Header>
              <Drawer.Body py="4" px="3">
                <Navigation close={() => setMobile(false)} />
              </Drawer.Body>
              <Drawer.Footer borderTopWidth="1px" borderColor="border.subtle" py="2.5" px="4">
                <Button size="xs" variant="outline" onClick={() => setMobile(false)}>
                  Close
                </Button>
              </Drawer.Footer>
            </Drawer.Content>
          </Drawer.Positioner>
        </Portal>
      </Drawer.Root>

      {addProjectDialog}

      {/* Remove Project Modal */}
      <Dialog.Root open={remove} onOpenChange={(e) => setRemove(e.open)}>
        <Portal>
          <Dialog.Backdrop />
          <Dialog.Positioner>
            <Dialog.Content bg="bg.panel" borderColor="border.default">
              <Dialog.Header borderBottomWidth="1px" borderColor="border.subtle" py="3.5" px="4.5">
                <Dialog.Title fontSize="sm" fontWeight="semibold">
                  Remove project from workspace?
                </Dialog.Title>
              </Dialog.Header>
              <Dialog.Body py="4" px="4.5">
                <Text fontSize="xs" color="fg.muted">
                  Your source files, repository history, and saved configuration on disk will remain untouched.
                </Text>
              </Dialog.Body>
              <Dialog.Footer borderTopWidth="1px" borderColor="border.subtle" py="3" px="4.5">
                <Button size="xs" variant="outline" onClick={() => setRemove(false)}>
                  Cancel
                </Button>
                <Button
                  size="xs"
                  colorPalette="red"
                  onClick={() =>
                    void api("/projects/" + pid, undefined, "DELETE")
                      .then(async () => {
                        setRemove(false)
                        setPid("")
                        await refresh()
                      })
                      .catch(error)
                  }
                >
                  Remove
                </Button>
              </Dialog.Footer>
            </Dialog.Content>
          </Dialog.Positioner>
        </Portal>
      </Dialog.Root>
    </Flex>
  )
}

function Dashboard() {
  const { runs, error, project } = useApp()
  const scan = runs.find((r) => r.command === "scan" && r.state === "completed")
  const [data, setData] = useState<Data>()

  useEffect(() => {
    setData(undefined)
    if (scan)
      void api<Run>("/runs/" + scan.id)
        .then((r) => setData(r.result?.report))
        .catch(error)
  }, [scan?.id, project.id, error])

  const summary = data?.summary || {}

  return (
    <Stack gap="4">
      {/* Primary Action & Target Header */}
      <Panel
        title="Migration Overview"
        subtitle={
          scan
            ? `Last scan: ${new Date(scan.created_at).toLocaleString()}`
            : "Not scanned yet"
        }
        actions={
          <HStack gap="2">
            <Button size="xs" colorPalette="gray" variant="solid" asChild>
              <Link to="/scan">Start scan</Link>
            </Button>
            <Button size="xs" variant="outline" asChild>
              <Link to="/workflow">
                {project.workflow?.step ? "Resume workflow" : "Start guided workflow"}
              </Link>
            </Button>
          </HStack>
        }
      >
        {scan ? (
          <Stack gap="3">
            <Flex
              p="3"
              bg="bg.subtle"
              borderWidth="1px"
              borderColor="border.subtle"
              rounded="md"
              justify="space-between"
              align="center"
              flexWrap="wrap"
              gap="2"
            >
              <HStack gap="3">
                <Box>
                  <Text fontSize="xs" color="fg.muted">
                    Target transition
                  </Text>
                  <Text fontSize="sm" fontWeight="semibold" fontFamily="mono" color="fg.default">
                    Odoo {data?.migration?.from} → {data?.migration?.to}
                  </Text>
                </Box>
                <Box w="1px" h="8" bg="border.subtle" />
                <Box>
                  <Text fontSize="xs" color="fg.muted">
                    Target symbol coverage
                  </Text>
                  <Badge size="sm" variant="outline" fontFamily="mono">
                    {data?.target_index_coverage || "unknown"}
                  </Badge>
                </Box>
              </HStack>
              <Text fontSize="2xs" color="fg.muted">
                Last scan: {new Date(scan.created_at).toLocaleString()}
              </Text>
            </Flex>

            <Text fontSize="2xs" color="fg.muted">
              Findings are static analysis results, not a guarantee of runtime compatibility.
            </Text>
          </Stack>
        ) : (
          <Empty
            title="No scan data available"
            action={
              <Button size="xs" colorPalette="gray" variant="solid" asChild>
                <Link to="/scan">Run initial scan</Link>
              </Button>
            }
          >
            Run your first scan to see a migration overview.
          </Empty>
        )}
      </Panel>

      {/* Triage Matrix: 4 High-Density Stat Tiles */}
      <Box>
        <Text
          fontSize="xs"
          fontWeight="semibold"
          color="fg.muted"
          mb="2"
        >
          Analysis triage
        </Text>
        <SimpleGrid columns={{ base: 2, lg: 4 }} gap="2.5">
          {[
            ["confirmed_blockers", "Confirmed blockers", "danger"],
            ["total_active", "Active findings", "warning"],
            ["high_confidence_review", "High-confidence review", "neutral"],
            ["total_waived", "Waived findings", "neutral"],
          ].map(([key, label, status]) => (
            <StatTile
              key={key}
              label={label}
              value={scan ? summary[key] ?? 0 : "—"}
              status={status as "neutral" | "danger" | "warning"}
            />
          ))}
        </SimpleGrid>
      </Box>

      {/* Two Columns: Environment Preflight & Quick Actions */}
      <SimpleGrid columns={{ base: 1, lg: 2 }} gap="4">
        {/* Environment Readiness */}
        <Panel
          title="Environment readiness"
          subtitle="Pre-flight diagnostic status"
          actions={
            <Button size="xs" variant="outline" asChild>
              <Link to="/environment">Inspect environment</Link>
            </Button>
          }
        >
          <Stack gap="2">
            {["doctor", "index", "validate"].map((cmd) => {
              const r = runs.find((item) => item.command === cmd)
              return (
                <Flex
                  key={cmd}
                  justify="space-between"
                  align="center"
                  p="2.5"
                  bg="bg.subtle"
                  rounded="sm"
                  borderWidth="1px"
                  borderColor="border.subtle"
                >
                  <HStack gap="2">
                    <Text fontSize="xs" fontWeight="semibold" textTransform="capitalize">
                      {cmd}
                    </Text>
                    <Text fontSize="2xs" color="fg.muted">
                      {cmd === "doctor"
                        ? "Local environment health"
                        : cmd === "index"
                        ? "Target source symbol index"
                        : "Post-fix validation suite"}
                    </Text>
                  </HStack>
                  {r ? <Status value={r.state} /> : <Text fontSize="2xs" color="fg.muted">Not run</Text>}
                </Flex>
              )
            })}
          </Stack>
        </Panel>

        {/* Quick Workflow Guide */}
        <Panel
          title="Remediation path"
          subtitle="Recommended next actions"
        >
          <Stack gap="2.5">
            <Flex
              p="2.5"
              bg="bg.subtle"
              rounded="sm"
              borderWidth="1px"
              borderColor="border.subtle"
              justify="space-between"
              align="center"
            >
              <Box>
                <Text fontSize="xs" fontWeight="semibold" color="fg.default">
                  1. Scan addons
                </Text>
                <Text fontSize="2xs" color="fg.muted">
                  Detect version-breaking API calls & deprecated XML tags
                </Text>
              </Box>
              <Button size="xs" variant="ghost" asChild>
                <Link to="/scan">Scan →</Link>
              </Button>
            </Flex>

            <Flex
              p="2.5"
              bg="bg.subtle"
              rounded="sm"
              borderWidth="1px"
              borderColor="border.subtle"
              justify="space-between"
              align="center"
            >
              <Box>
                <Text fontSize="xs" fontWeight="semibold" color="fg.default">
                  2. Review & apply codemods
                </Text>
                <Text fontSize="2xs" color="fg.muted">
                  Preview unified diffs and apply safe mechanical patches
                </Text>
              </Box>
              <Button size="xs" variant="ghost" asChild>
                <Link to="/fixes">Fixes →</Link>
              </Button>
            </Flex>

            <Flex
              p="2.5"
              bg="bg.subtle"
              rounded="sm"
              borderWidth="1px"
              borderColor="border.subtle"
              justify="space-between"
              align="center"
            >
              <Box>
                <Text fontSize="xs" fontWeight="semibold" color="fg.default">
                  3. Validate idempotence
                </Text>
                <Text fontSize="2xs" color="fg.muted">
                  Confirm clean syntax and zero remaining mechanical fixes
                </Text>
              </Box>
              <Button size="xs" variant="ghost" asChild>
                <Link to="/validation">Validate →</Link>
              </Button>
            </Flex>
          </Stack>
        </Panel>
      </SimpleGrid>

      {/* Recent Operations Log */}
      <Panel
        title="Recent operations"
        subtitle="Execution history"
        actions={
          <Button size="xs" variant="outline" asChild>
            <Link to="/runs">All runs</Link>
          </Button>
        }
      >
        {runs.length ? (
          <RunList runs={runs.slice(0, 6)} />
        ) : (
          <Empty title="No operations executed">
            Your operations will appear here.
          </Empty>
        )}
      </Panel>
    </Stack>
  )
}

function RunList({
  runs,
  onSelect,
}: {
  runs: Run[]
  onSelect?: (r: Run) => void
}) {
  const { refresh, error } = useApp()

  return (
    <Table.ScrollArea
      overflowX="auto"
      borderWidth="1px"
      borderColor="border.subtle"
      rounded="md"
      bg="bg.panel"
    >
      <Table.Root size="sm" striped interactive>
        <Table.Header bg="bg.subtle">
          <Table.Row>
            {["Operation", "Started", "Status", "Exit", ""].map((s) => (
              <Table.ColumnHeader
                key={s}
                fontSize="xs"
                fontWeight="medium"
                color="fg.muted"
                py="2"
                px="3"
                borderBottomWidth="1px"
                borderColor="border.subtle"
              >
                {s}
              </Table.ColumnHeader>
            ))}
          </Table.Row>
        </Table.Header>
        <Table.Body>
          {runs.map((r) => (
            <Table.Row key={r.id} _hover={{ bg: "bg.subtle" }}>
              <Table.Cell py="2" px="3" borderBottomWidth="1px" borderColor="border.subtle">
                <Text fontSize="xs" fontWeight="semibold" fontFamily="mono" color="fg.default">
                  {r.command}
                </Text>
              </Table.Cell>
              <Table.Cell
                py="2"
                px="3"
                fontSize="2xs"
                color="fg.muted"
                borderBottomWidth="1px"
                borderColor="border.subtle"
              >
                {new Date(r.created_at).toLocaleString()}
              </Table.Cell>
              <Table.Cell py="2" px="3" borderBottomWidth="1px" borderColor="border.subtle">
                <Status value={r.state} />
              </Table.Cell>
              <Table.Cell
                py="2"
                px="3"
                fontSize="2xs"
                fontFamily="mono"
                color="fg.muted"
                borderBottomWidth="1px"
                borderColor="border.subtle"
              >
                {r.exit_code !== undefined ? `exit ${r.exit_code}` : "—"}
              </Table.Cell>
              <Table.Cell
                py="2"
                px="3"
                textAlign="right"
                borderBottomWidth="1px"
                borderColor="border.subtle"
              >
                <HStack justify="end" gap="1.5">
                  {onSelect ? (
                    <Button size="xs" variant="outline" onClick={() => onSelect(r)}>
                      View
                    </Button>
                  ) : (
                    <Button size="xs" asChild variant="outline">
                      <Link to="/runs">View runs</Link>
                    </Button>
                  )}
                  {r.state === "queued" && (
                    <Button
                      size="xs"
                      variant="ghost"
                      colorPalette="red"
                      onClick={() =>
                        void api("/runs/" + r.id, undefined, "DELETE")
                          .then(refresh)
                          .catch(error)
                      }
                    >
                      Cancel
                    </Button>
                  )}
                </HStack>
              </Table.Cell>
            </Table.Row>
          ))}
        </Table.Body>
      </Table.Root>
    </Table.ScrollArea>
  )
}

function Runs() {
  const { runs, rules, error, project } = useApp()
  const [selected, setSelected] = useState("")
  const [detail, setDetail] = useState<Run>()
  const state = runs.find((r) => r.id === selected)?.state

  useEffect(() => {
    setSelected("")
    setDetail(undefined)
  }, [project.id])

  useEffect(() => {
    if (!selected) return
    const load = () => api<Run>("/runs/" + selected).then(setDetail).catch(error)
    void load()
    const t = setInterval(() => {
      if (["queued", "running"].includes(state || "")) void load()
    }, 1000)
    return () => clearInterval(t)
  }, [selected, state, error])

  return (
    <Stack gap="4">
      <Panel
        title="Operation history"
        badge={
          <Badge size="sm" variant="subtle" colorPalette="gray" fontFamily="mono">
            {runs.length} runs
          </Badge>
        }
      >
        {runs.length ? (
          <RunList runs={runs} onSelect={(r) => setSelected(r.id)} />
        ) : (
          <Empty title="No operations recorded">No operations yet.</Empty>
        )}
      </Panel>
      {detail && <RunView run={detail} rules={rules} />}
    </Stack>
  )
}

function Environment() {
  return (
    <Tabs.Root defaultValue="doctor" lazyMount unmountOnExit>
      <Tabs.List bg="bg.panel" p="1" rounded="md" borderWidth="1px" borderColor="border.subtle" mb="4">
        <Tabs.Trigger
          value="doctor"
          fontSize="xs"
          fontWeight="semibold"
          px="3"
          py="1.5"
          rounded="sm"
        >
          Doctor
        </Tabs.Trigger>
        <Tabs.Trigger
          value="index"
          fontSize="xs"
          fontWeight="semibold"
          px="3"
          py="1.5"
          rounded="sm"
        >
          Target Index
        </Tabs.Trigger>
        <Tabs.Trigger
          value="rules"
          fontSize="xs"
          fontWeight="semibold"
          px="3"
          py="1.5"
          rounded="sm"
        >
          Rule Reference
        </Tabs.Trigger>
      </Tabs.List>
      <Tabs.Content value="doctor">
        <Operation command="doctor" />
      </Tabs.Content>
      <Tabs.Content value="index">
        <Operation command="index" />
      </Tabs.Content>
      <Tabs.Content value="rules">
        <Operation command="explain" />
      </Tabs.Content>
    </Tabs.Root>
  )
}

function Baselines() {
  const { project, error } = useApp()
  const [path, setPath] = useState("")
  const [baseline, setBaseline] = useState<Data>()

  return (
    <Stack gap="4">
      <Operation command="baseline" />
      <Panel title="Inspect a baseline">
        <PathField
          pid={project.id}
          label="Baseline path"
          value={path}
          onChange={setPath}
          help="Open a saved baseline JSON file to inspect active waivers."
        />
        <Box pt="1">
          <Button
            size="xs"
            variant="outline"
            disabled={!path}
            onClick={() =>
              void api(`/projects/${project.id}/baseline?path=${encodeURIComponent(path)}`)
                .then(setBaseline)
                .catch(error)
            }
          >
            Open baseline
          </Button>
        </Box>
        {baseline && (
          <Box pt="2">
            <DataTable
              rows={baseline.entries}
              columns={[
                ["rule_id", "Rule"],
                ["file_path", "File"],
                ["reason", "Reason"],
              ]}
            />
          </Box>
        )}
        <Box pt="2">
          <Button asChild variant="plain" size="xs">
            <Link to="/scan">Use a baseline in a scan →</Link>
          </Button>
        </Box>
      </Panel>
    </Stack>
  )
}
