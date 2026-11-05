import { describe, expect, it } from "vitest"
import { render, screen } from "@testing-library/react"
import { ChakraProvider, defaultSystem } from "@chakra-ui/react"
import { DiffView, diffRows } from "./DiffView"
import { findingGroup } from "./Findings"
describe("review data",()=>{
 it("numbers removed, added and context lines correctly",()=>{
   const rows=diffRows("--- a/x\n+++ b/x\n@@ -4,2 +4,2 @@\n-old\n+new\n unchanged\n")
   expect(rows[3]).toMatchObject({old:"4",next:"",type:"removed"})
   expect(rows[4]).toMatchObject({old:"",next:"4",type:"added"})
   expect(rows[5]).toMatchObject({old:"5",next:"5",type:"context"})
 })
 it("renders untrusted code as text rather than HTML",()=>{
   render(<ChakraProvider value={defaultSystem}><DiffView items={[{file_path:"x.xml",original_digest:"abc",diff:"@@ -1 +1 @@\n-<script>alert(1)</script>\n+<list/>\n"}]}/></ChakraProvider>)
   expect(document.querySelector("script")).toBeNull()
   expect(screen.getByText("x.xml")).toBeInTheDocument()
   expect(screen.getByLabelText("Diff display")).toHaveValue("unified")
 })
 it("keeps confirmed blockers ahead of safe-fix classification",()=>{
   expect(findingGroup({scope:"runtime",impact:"blocker",confidence:"confirmed",fix_policy:"safe_auto",fix_risk:"mechanical"})).toBe("confirmed_blockers")
   expect(findingGroup({scope:"test",impact:"blocker",confidence:"confirmed"})).toBe("test_only")
 })
})
