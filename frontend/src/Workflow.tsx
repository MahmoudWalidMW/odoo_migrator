import {
  Badge,
  Box,
  Button,
  Flex,
  HStack,
  Progress,
  SimpleGrid,
  Stack,
  Text,
} from "@chakra-ui/react"
import { Link } from "react-router-dom"
import { api } from "./api"
import { useApp } from "./context"
import { Panel } from "./ui"
import { Settings } from "./Settings"
import { Operation } from "./Operations"
import { Reports } from "./Reports"

const titles = [
  "Configure",
  "Doctor",
  "Target Index",
  "Scan",
  "Review & Fix",
  "Validate",
  "Final Report",
]

const descriptions = [
  "Review target Odoo versions and source addon directories.",
  "Check local Python environment and dependency readiness.",
  "Build or verify upstream Odoo symbol definitions index.",
  "Run full static analysis across your custom addons.",
  "Inspect diffs and apply validated mechanical fixes.",
  "Verify syntax, imports, and check migration idempotence.",
  "Audit final migration diffs and review remaining blockers.",
]

export function Workflow() {
  const { project, error, refresh } = useApp()
  const step = project.workflow?.step || 0

  async function move(next: number, skip = false) {
    try {
      await api(`/projects/${project.id}/workflow`, { step: next, skip_fix: skip }, "PUT")
      await refresh()
    } catch (e) {
      error(e)
    }
  }

  const progressPercent = Math.min(100, Math.round(((step + 1) / (titles.length + 1)) * 100))

  return (
    <Stack gap="4">
      {/* Workflow Navigation Header */}
      <Panel
        title="Guided Migration Pipeline"
        subtitle={`Stage ${Math.min(step + 1, titles.length)} of ${titles.length}`}
        badge={
          <Badge
            size="sm"
            variant="subtle"
            colorPalette="gray"
            fontFamily="mono"
          >
            {step >= 7 ? "Completed" : "In progress"}
          </Badge>
        }
        actions={
          <HStack gap="2">
            <Button
              size="xs"
              variant="outline"
              disabled={step === 0}
              onClick={() => void move(step - 1)}
            >
              Back
            </Button>
            {step === 4 && (
              <Button size="xs" variant="outline" onClick={() => void move(5, true)}>
                Skip applying fixes
              </Button>
            )}
            <Button
              size="xs"
              colorPalette="gray"
              variant="solid"
              disabled={step === 7}
              onClick={() => void move(step + 1)}
            >
              Next
            </Button>
          </HStack>
        }
      >
        {/* Step Progression Bar / Pipeline */}
        <Box>
          <Progress.Root value={progressPercent} size="xs" colorPalette="gray" mb="3">
            <Progress.Track bg="bg.subtle">
              <Progress.Range />
            </Progress.Track>
          </Progress.Root>

          {/* Stepper Pipeline Grid */}
          <SimpleGrid columns={{ base: 2, sm: 4, lg: 7 }} gap="2">
            {titles.map((title, index) => {
              const isCurrent = step === index
              const isPast = step > index

              return (
                <Box
                  key={title}
                  p="2.5"
                  rounded="md"
                  borderWidth="1px"
                  borderColor={
                    isCurrent
                      ? "border.emphasized"
                      : "border.subtle"
                  }
                  bg={
                    isCurrent
                      ? "bg.subtle"
                      : isPast
                      ? "bg.panel"
                      : "bg.canvas"
                  }
                  cursor={index <= step ? "pointer" : "default"}
                  onClick={() => {
                    if (index < step) void move(index)
                  }}
                  transition="all 0.15s ease"
                >
                  <HStack justify="space-between" mb="1">
                    <Text
                      fontSize="2xs"
                      fontFamily="mono"
                      color="fg.muted"
                      fontWeight="bold"
                    >
                      0{index + 1}
                    </Text>
                    <Box
                      w="1.5"
                      h="1.5"
                      rounded="full"
                      bg={isCurrent ? "fg.default" : isPast ? "green.500" : "border.default"}
                    />
                  </HStack>
                  <Text
                    fontSize="xs"
                    fontWeight={isCurrent ? "semibold" : "medium"}
                    color={isCurrent ? "fg.default" : isPast ? "fg.default" : "fg.muted"}
                    truncate
                  >
                    {title}
                  </Text>
                </Box>
              )
            })}
          </SimpleGrid>
        </Box>

        {/* Current Stage Summary Banner */}
        <Flex
          justify="space-between"
          align="center"
          p="3"
          bg="bg.subtle"
          borderWidth="1px"
          borderColor="border.subtle"
          rounded="md"
          flexWrap="wrap"
          gap="2"
        >
          <Box>
            <Text fontSize="xs" fontWeight="semibold" color="fg.default">
              Current stage: {step < 7 ? titles[step] : "Review complete"}
            </Text>
            <Text fontSize="2xs" color="fg.muted">
              {step < 7
                ? descriptions[step]
                : "All automated migration checks, fixes, and validation passes have been audited."}
            </Text>
          </Box>
        </Flex>
      </Panel>

      {/* Stage Views */}
      {step === 0 && <Settings />}

      {step >= 1 && step <= 6 && (
        <Operation
          key={step}
          command={["", "doctor", "index", "scan", "fix", "validate", "scan"][step]}
          workflowStep={step}
          title={step === 6 ? "Final scan after review" : undefined}
        />
      )}

      {step === 6 && <Reports />}

      {step === 7 && (
        <Panel
          title="Workflow review complete"
          badge={
            <Badge size="sm" variant="subtle" colorPalette="green">
              PASSED
            </Badge>
          }
        >
          <Stack gap="3">
            <Text fontSize="sm" color="fg.default" lineHeight="relaxed">
              Your migration run reports are saved. Note that remaining blockers and validation findings
              still require manual developer attention; automated migration is not a guarantee of Odoo
              runtime compatibility.
            </Text>
            <HStack gap="3" pt="2">
              <Button asChild size="sm" colorPalette="blue">
                <Link to="/reports">Review and compare reports</Link>
              </Button>
              <Button size="sm" variant="outline" onClick={() => void move(0)}>
                Restart workflow pipeline
              </Button>
            </HStack>
          </Stack>
        </Panel>
      )}
    </Stack>
  )
}
