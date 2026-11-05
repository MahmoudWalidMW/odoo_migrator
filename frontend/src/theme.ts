import { createSystem, defaultConfig, defineConfig } from "@chakra-ui/react"

const customConfig = defineConfig({
  theme: {
    tokens: {
      fonts: {
        heading: {
          value: 'Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", sans-serif',
        },
        body: {
          value: 'Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", sans-serif',
        },
        mono: {
          value: '"JetBrains Mono", "SFMono-Regular", Menlo, Monaco, Consolas, "Liberation Mono", "Courier New", monospace',
        },
      },
      fontSizes: {
        "2xs": { value: "0.775rem" },
        xs: { value: "0.875rem" },
        sm: { value: "1rem" },
        md: { value: "1.125rem" },
        lg: { value: "1.25rem" },
        xl: { value: "1.45rem" },
        "2xl": { value: "1.75rem" },
        "3xl": { value: "2.125rem" },
        "4xl": { value: "2.625rem" },
      },
      radii: {
        xs: { value: "3px" },
        sm: { value: "4px" },
        md: { value: "6px" },
        lg: { value: "8px" },
        xl: { value: "12px" },
      },
    },
    semanticTokens: {
      colors: {
        bg: {
          canvas: {
            value: { _light: "#f8fafc", _dark: "#0c0d0e" },
          },
          panel: {
            value: { _light: "#ffffff", _dark: "#141517" },
          },
          subtle: {
            value: { _light: "#f1f5f9", _dark: "#1b1c1e" },
          },
          muted: {
            value: { _light: "#e2e8f0", _dark: "#242528" },
          },
          emphasized: {
            value: { _light: "#cbd5e1", _dark: "#2c2d31" },
          },
        },
        border: {
          DEFAULT: {
            value: { _light: "#e2e8f0", _dark: "#28292c" },
          },
          subtle: {
            value: { _light: "#edf2f7", _dark: "#1d1e21" },
          },
          muted: {
            value: { _light: "#cbd5e1", _dark: "#303236" },
          },
          emphasized: {
            value: { _light: "#94a3b8", _dark: "#404247" },
          },
        },
        fg: {
          DEFAULT: {
            value: { _light: "#0f172a", _dark: "#f2f3f5" },
          },
          muted: {
            value: { _light: "#64748b", _dark: "#9da1a8" },
          },
          subtle: {
            value: { _light: "#94a3b8", _dark: "#686c75" },
          },
        },
      },
    },
  },
})

export const system = createSystem(defaultConfig, customConfig)
