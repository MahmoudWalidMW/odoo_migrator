import { useMemo, useState } from "react"
import { Badge, Button, Drawer, Heading, HStack, Portal, SimpleGrid, Stack, Table, Text, Code, Box } from "@chakra-ui/react"
import { type Data, pretty } from "./api"
import { Empty, Panel, SelectField, Status, TextField } from "./ui"

export function findingGroup(f:Data) {
  if(f.scope==="test")return "test_only"
  if(f.scope==="demo")return "demo_only"
  if(["vendor","description","generated"].includes(f.scope))return "vendor_description"
  if(f.impact==="blocker"&&f.confidence==="confirmed")return "confirmed_blockers"
  if(f.fix_policy==="safe_auto"&&f.fix_risk==="mechanical")return "safe_fixes_available"
  if(["behavior","security"].includes(f.impact))return "behavior_security_review"
  if(f.impact==="deprecation")return "deprecations"
  if(["high","confirmed"].includes(f.confidence))return "high_confidence_review"
  return "low_confidence"
}
export function Findings({report,rules}: {report:Data;rules:Data[]}) {
  const [query,setQuery]=useState(""),[filters,setFilters]=useState<Record<string,string>>({}),[page,setPage]=useState(0),[selected,setSelected]=useState<Data>()
  const findings:Data[]=report.findings || []
  const moduleName=(f:Data)=>f.metadata?.module||f.file_path.split("/")[0]
  const value=(f:Data,key:string)=> key==="group"?findingGroup(f):key==="module"?moduleName(f):f[key]
  const filtered=useMemo(()=>findings.filter(f=>{
    if(!filters.status && f.status==="waived")return false
    return (!query || [f.title,f.rule_id,f.file_path,f.message].join(" ").toLowerCase().includes(query.toLowerCase()))
      && Object.entries(filters).every(([key,val])=>!val||value(f,key)===val)
  }),[findings,query,filters])
  const limit=25, pages=Math.max(1,Math.ceil(filtered.length/limit)), current=Math.min(page,pages-1)
  const rule=rules.find(r=>r.rule_id===selected?.rule_id)
  return <Stack gap="4"><Panel title="Findings"><TextField label="Search findings" value={query} onChange={v=>{setQuery(v);setPage(0)}}/>
    <SimpleGrid columns={{base:1,md:3,lg:6}} gap="3">{[["module","Module"],["file_path","File"],["rule_id","Rule"],["group","Group"],["confidence","Confidence"],["status","Status"]].map(([key,label])=><SelectField key={key} label={label} value={filters[key]||""} onChange={v=>{setFilters({...filters,[key]:v});setPage(0)}} options={[["",key==="status"?"Active findings":"All"],...Array.from(new Set(findings.map(f=>String(value(f,key))))).sort().map(v=>[v,v.replaceAll("_"," ")] as [string,string])]}/>)}</SimpleGrid>
    <Text color="fg.muted">{filtered.length} findings · {report.summary?.total_waived || 0} waived</Text>
    {!filtered.length?<Empty>No findings match these filters.</Empty>:<Table.ScrollArea><Table.Root size="sm" striped><Table.Header><Table.Row>{["Impact","Confidence","Location","Rule & finding","Fix policy",""].map(t=><Table.ColumnHeader key={t}>{t}</Table.ColumnHeader>)}</Table.Row></Table.Header><Table.Body>{filtered.slice(current*limit,(current+1)*limit).map((f,i)=><Table.Row key={f.fingerprint+i}><Table.Cell><Status value={f.impact}/></Table.Cell><Table.Cell>{f.confidence}</Table.Cell><Table.Cell><Text>{moduleName(f)}</Text><Text color="fg.muted" fontSize="xs">{f.file_path}:{f.start_line}</Text></Table.Cell><Table.Cell><Text fontWeight="medium">{f.title}</Text><Code>{f.rule_id}</Code></Table.Cell><Table.Cell><Badge>{f.fix_policy}</Badge></Table.Cell><Table.Cell><Button size="xs" variant="outline" onClick={()=>setSelected(f)}>Details</Button></Table.Cell></Table.Row>)}</Table.Body></Table.Root></Table.ScrollArea>}
    <HStack justify="space-between"><Button variant="outline" disabled={current===0} onClick={()=>setPage(current-1)}>Previous</Button><Text>Page {current+1} of {pages}</Text><Button variant="outline" disabled={current+1>=pages} onClick={()=>setPage(current+1)}>Next</Button></HStack>
  </Panel>
  <Drawer.Root open={!!selected} onOpenChange={e=>{if(!e.open)setSelected(undefined)}} size="lg"><Portal><Drawer.Backdrop/><Drawer.Positioner><Drawer.Content><Drawer.Header><Drawer.Title>{selected?.title}</Drawer.Title></Drawer.Header><Drawer.Body><Stack gap="5">
    <HStack><Status value={selected?.impact||""}/><Badge>{selected?.confidence}</Badge><Badge>{selected?.fix_policy}</Badge><Badge>{selected?.fix_risk}</Badge></HStack>
    <Code>{selected?.file_path}:{selected?.start_line}</Code><Text>{selected?.message}</Text>
    <Heading size="sm">Recommended action</Heading><Text>{rule?.suggestion||selected?.suggestion}</Text>
    <Heading size="sm">Why this rule exists</Heading><Text>{rule?.explanation}</Text>
    <Heading size="sm">Evidence</Heading><Box as="pre" fontFamily="mono" fontSize="sm" whiteSpace="pre-wrap" overflowWrap="anywhere">{pretty(selected?.evidence)}</Box>
    <Heading size="sm">Target context</Heading><Box as="pre" fontSize="sm" whiteSpace="pre-wrap">{pretty(selected?.target_context)}</Box>
  </Stack></Drawer.Body><Drawer.Footer><Button variant="outline" onClick={()=>setSelected(undefined)}>Close</Button></Drawer.Footer></Drawer.Content></Drawer.Positioner></Portal></Drawer.Root>
  </Stack>
}
