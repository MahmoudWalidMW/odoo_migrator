import { StrictMode } from "react"
import { createRoot } from "react-dom/client"
import { BrowserRouter } from "react-router-dom"
import { ChakraProvider, defaultSystem } from "@chakra-ui/react"
import { ThemeProvider } from "next-themes"
import App from "./App"
createRoot(document.getElementById("root")!).render(
 <StrictMode><ChakraProvider value={defaultSystem}><ThemeProvider attribute="class" defaultTheme="system" enableSystem disableTransitionOnChange><BrowserRouter><App/></BrowserRouter></ThemeProvider></ChakraProvider></StrictMode>,
)
