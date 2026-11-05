import { Box, Button, Code, HStack, SimpleGrid, Stack, Text } from "@chakra-ui/react"
import { type Run, type Data, pretty } from "./api"
import { DataTable, Panel, Status } from "./ui"
import { Findings } from "./Findings"
import { DiffView } from "./DiffView"

export function RunView({run,rules}: {run:Run;rules:Data[]}) {
  const result=run.result
  const seconds=run.started_at ? Math.max(0,Math.floor((new Date(run.finished_at||Date.now()).getTime()-new Date(run.started_at).getTime())/1000)) : 0
  return <Stack gap="4"><Panel title={run.command+" · "+new Date(run.created_at).toLocaleString()}>
    <HStack flexWrap="wrap"><Status value={run.state}/>{run.exit_code!==undefined&&<Text>Exit code {run.exit_code}</Text>}<Text color="fg.muted">{seconds}s</Text><Button size="xs" variant="outline" onClick={()=>void navigator.clipboard.writeText("cd "+shellQuote(run.cwd)+"\n"+run.command_text)}>Copy command</Button>{result&&<Button size="xs" variant="outline" asChild><a href={`/api/v1/runs/${run.id}/download`}>Download JSON</a></Button>}</HStack>
    <Text fontSize="sm" color="fg.muted">Working directory: {run.cwd}</Text><Code whiteSpace="pre-wrap" wordBreak="break-all">{run.command_text}</Code>
    {run.events.map((event,i)=><Text key={i} fontSize="sm" color="fg.muted">{new Date(event.at).toLocaleTimeString()} · {event.message}</Text>)}
    {result?.error && <Text color="fg.error">{result.error}</Text>}
    {(result?.summary||result?.accounting)&&<SimpleGrid columns={{base:2,md:4}} gap="4">{Object.entries(result.summary||result.accounting).filter(([,v])=>typeof v!=="object").map(([key,v])=><Box key={key}><Text color="fg.muted" fontSize="xs">{key.replaceAll("_"," ")}</Text><Text fontSize="lg" fontWeight="semibold">{String(v)}</Text></Box>)}</SimpleGrid>}
    {result?.checks&&<DataTable rows={result.checks.map((c:Data)=>({...c,status:c.passed?"PASS":"FAIL"}))} columns={[["name","Check"],["status","Status"],["message","Message"],["details","Details"]]}/>}
    {result?.issues&&<DataTable rows={result.issues} columns={[["category","Category"],["file_path","File"],["line","Line"],["message","Message"]]}/>}
    {result?.results&&<DataTable rows={result.results} columns={[["file_path","File"],["rule_id","Rule"],["status","Status"],["reason","Reason"]]}/>}
    {result?.diagnostics?.length>0&&<DataTable rows={result?.diagnostics} columns={[["code","Code"],["message","Message"]]}/>}
    {result?.baseline&&<DataTable rows={result.baseline.entries} columns={[["rule_id","Rule"],["file_path","File"],["reason","Waiver reason"]]}/>}
    {result?.rule&&<Box as="pre" whiteSpace="pre-wrap">{pretty(result.rule)}</Box>}
  </Panel>{result?.report&&<><Findings report={result.report} rules={rules}/>{result.report.diagnostics?.length>0&&<Panel title="Diagnostics"><DataTable rows={result.report.diagnostics} columns={[["code","Code"],["message","Message"]]}/></Panel>}</>}
  {result?.diffs?.length>0&&<DiffView items={result?.diffs}/>}
  </Stack>
}
function shellQuote(value:string){return "'"+value.replaceAll("'","'\\''")+"'"}
