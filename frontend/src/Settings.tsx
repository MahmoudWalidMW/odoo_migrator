import { useEffect, useState } from "react"
import {
  Badge,
  Box,
  Button,
  Flex,
  Heading,
  HStack,
  SimpleGrid,
  Stack,
  Text,
} from "@chakra-ui/react"
import { api, type Data, lines } from "./api"
import { useApp } from "./context"
import { Panel, PathField, TextField } from "./ui"
import { Toggle } from "./Operations"

export function Settings() {
  const { project, error, refresh } = useApp()
  const [data, setData] = useState<Data>()
  const [name, setName] = useState(project.name)
  const [root, setRoot] = useState(project.root)
  const [configPath, setConfigPath] = useState(project.config_path)
  const [saved, setSaved] = useState(false)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    setName(project.name)
    setRoot(project.root)
    setConfigPath(project.config_path)
    void api(`/projects/${project.id}/settings`).then(setData).catch(error)
  }, [project.id])

  if (!data) {
    return (
      <Panel title="Project Settings">
        <Text fontSize="sm" color="fg.muted">
          Loading project settings…
        </Text>
      </Panel>
    )
  }

  const cfg = data.config

  function update(section: string, key: string, value: unknown) {
    setSaved(false)
    setData((d) => ({
      ...d,
      config: {
        ...d!.config,
        [section]: {
          ...d!.config[section],
          [key]: value,
        },
      },
    }))
  }

  async function save() {
    setBusy(true)
    try {
      let expected = data!.text
      if (name !== project.name || root !== project.root || configPath !== project.config_path) {
        await api(`/projects/${project.id}`, { name, root, config_path: configPath }, "PATCH")
        expected = (await api<Data>(`/projects/${project.id}/settings`)).text
      }
      setData(await api(`/projects/${project.id}/settings`, { config: cfg, expected_text: expected }, "PUT"))
      setSaved(true)
      await refresh()
    } catch (e) {
      error(e)
    } finally {
      setBusy(false)
    }
  }

  return (
    <Stack gap="4">
      <Panel
        title="Project Settings"
        subtitle={`Configuration loaded from ${data.path}`}
        badge={
          <Badge size="sm" variant="outline" fontFamily="mono">
            odoo-migrator.toml
          </Badge>
        }
      >
        <Stack gap="5">
          {/* Section: Project Identity */}
          <Box>
            <Text
              fontSize="2xs"
              fontWeight="semibold"
              textTransform="uppercase"
              letterSpacing="wider"
              color="fg.muted"
              mb="2"
            >
              Project Identity & Local Paths
            </Text>
            <SimpleGrid columns={{ base: 1, md: 2 }} gap="3.5">
              <TextField label="Project name" value={name} onChange={setName} />
              <TextField label="Project folder" value={root} onChange={setRoot} />
            </SimpleGrid>
            <Box mt="3">
              <TextField
                label="Configuration file within project"
                value={configPath}
                onChange={setConfigPath}
                help="Path relative to the project folder."
              />
            </Box>
            <Text fontSize="2xs" color="fg.muted" mt="2" fontFamily="mono">
              Current configuration: {data.path}
            </Text>
          </Box>

          {/* Section: Addons Paths */}
          <Box pt="2" borderTopWidth="1px" borderColor="border.subtle">
            <Text
              fontSize="2xs"
              fontWeight="semibold"
              textTransform="uppercase"
              letterSpacing="wider"
              color="fg.muted"
              mb="2"
            >
              Addons Directories
            </Text>
            <PathField
              pid={project.id}
              label="Addons directory to add"
              value=""
              onChange={(v) =>
                update("project", "addons_paths", [
                  ...cfg.project.addons_paths.filter((x: string) => x !== "./custom_addons"),
                  v,
                ])
              }
            />
            <Box mt="3">
              <TextField
                label="Addons paths"
                value={cfg.project.addons_paths.join("\n")}
                onChange={(v) => update("project", "addons_paths", lines(v))}
                multiline
                help="One local path per line. Relative paths are resolved against the project root."
              />
            </Box>
          </Box>

          {/* Section: Migration Targets */}
          <Box pt="2" borderTopWidth="1px" borderColor="border.subtle">
            <Text
              fontSize="2xs"
              fontWeight="semibold"
              textTransform="uppercase"
              letterSpacing="wider"
              color="fg.muted"
              mb="2"
            >
              Migration Target Versions
            </Text>
            <SimpleGrid columns={{ base: 1, md: 2 }} gap="3.5">
              <TextField
                label="Source Odoo version"
                type="number"
                value={String(cfg.migration.from_version)}
                onChange={(v) => update("migration", "from_version", Number(v))}
              />
              <TextField
                label="Target Odoo version"
                type="number"
                value={String(cfg.migration.to_version)}
                onChange={(v) => update("migration", "to_version", Number(v))}
              />
            </SimpleGrid>
          </Box>

          {/* Section: Upstream Reference Sources */}
          <Box pt="2" borderTopWidth="1px" borderColor="border.subtle">
            <Text
              fontSize="2xs"
              fontWeight="semibold"
              textTransform="uppercase"
              letterSpacing="wider"
              color="fg.muted"
              mb="2"
            >
              Upstream Odoo Source References
            </Text>
            <Stack gap="3">
              <PathField
                pid={project.id}
                label="Community source"
                value={cfg.target.community_path || ""}
                onChange={(v) => update("target", "community_path", v)}
                help="Local path to target version Odoo Community source code."
              />
              <PathField
                pid={project.id}
                label="Enterprise source (optional)"
                value={cfg.target.enterprise_path || ""}
                onChange={(v) => update("target", "enterprise_path", v || null)}
                help="Local path to target version Odoo Enterprise source code."
              />
            </Stack>
          </Box>

          {/* Section: Analysis & Scan Flags */}
          <Box pt="2" borderTopWidth="1px" borderColor="border.subtle">
            <Text
              fontSize="2xs"
              fontWeight="semibold"
              textTransform="uppercase"
              letterSpacing="wider"
              color="fg.muted"
              mb="2"
            >
              Active Analysis Checkers
            </Text>
            <SimpleGrid columns={{ base: 1, sm: 2, md: 3 }} gap="3">
              {Object.keys(cfg.scan).map((key) => (
                <Box key={key} p="2.5" bg="bg.subtle" rounded="sm">
                  <Toggle
                    label={key.replaceAll("_", " ")}
                    value={cfg.scan[key]}
                    onChange={(v) => update("scan", key, v)}
                  />
                </Box>
              ))}
            </SimpleGrid>
          </Box>

          {/* Section: Output Options */}
          <Box pt="2" borderTopWidth="1px" borderColor="border.subtle">
            <Text
              fontSize="2xs"
              fontWeight="semibold"
              textTransform="uppercase"
              letterSpacing="wider"
              color="fg.muted"
              mb="2"
            >
              Output & Artifacts
            </Text>
            <PathField
              pid={project.id}
              label="JSON report output"
              value={cfg.output.json_report}
              onChange={(v) => update("output", "json_report", v)}
            />
          </Box>

          {/* Save Action & Notice */}
          <Box pt="2">
            <Text fontSize="2xs" color="fg.muted" mb="3">
              Saving preserves TOML comments and resets workflow progress. Existing reports remain available.
            </Text>
            <HStack gap="3">
              <Button
                colorPalette="gray"
                variant="solid"
                size="sm"
                loading={busy}
                onClick={() => void save()}
              >
                Save settings
              </Button>
              {saved && (
                <Badge size="sm" variant="subtle" colorPalette="green">
                  Settings saved
                </Badge>
              )}
            </HStack>
          </Box>
        </Stack>
      </Panel>
    </Stack>
  )
}
