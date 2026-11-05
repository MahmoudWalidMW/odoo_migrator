import { useCallback, useEffect, useState } from "react"
import { useTheme } from "next-themes"
import { Link, NavLink, Route, Routes, useLocation } from "react-router-dom"
import { Alert, Box, Button, Dialog, Drawer, Flex, Heading, HStack, NativeSelect, Portal, SimpleGrid, Stack, Table, Text, Tabs } from "@chakra-ui/react"
import { api, session, type Data, type Project, type Run } from "./api"
import { Context, useApp } from "./context"
import { DataTable, Empty, Panel, PathField, SelectField, Status, TextField } from "./ui"
import { Operation } from "./Operations"
import { Settings } from "./Settings"
import { Reports } from "./Reports"
import { Workflow } from "./Workflow"
import { RunView } from "./RunView"

const navigation=[["/","Dashboard"],["/workflow","Guided Workflow"],["/scan","Scan & Findings"],["/fixes","Fixes & Diff"],["/validation","Validation"],["/reports","Reports"],["/baselines","Baselines"],["/runs","Runs"],["/environment","Environment"],["/settings","Project Settings"]]
function Navigation({close}: {close?:()=>void}){
 const location=useLocation()
 return <Stack gap="1">{navigation.map(([path,title])=><Button key={path} asChild variant={location.pathname===path?"subtle":"ghost"} colorPalette={location.pathname===path?"blue":"gray"} justifyContent="start"><NavLink to={path} onClick={close}>{title}</NavLink></Button>)}</Stack>
}
export default function App(){
 const [projects,setProjects]=useState<Project[]>([]),[pid,setPid]=useState(localStorage.getItem("migrator-project")||""),[runs,setRuns]=useState<Run[]>([]),[rules,setRules]=useState<Data[]>([])
 const [message,setMessage]=useState(""),[ready,setReady]=useState(false),[newOpen,setNewOpen]=useState(false),[mobile,setMobile]=useState(false)
 const [name,setName]=useState(""),[root,setRoot]=useState(""),[config,setConfig]=useState("odoo-migrator.toml"),[saving,setSaving]=useState(false)
 const [remove,setRemove]=useState(false)
 const {theme,setTheme}=useTheme()
 const error=useCallback((e:unknown)=>setMessage(e instanceof Error?e.message:String(e)),[])
 const refresh=useCallback(async()=>{
   const next=await api<Project[]>("/projects")
   setProjects(next)
   if(pid && next.some(p=>p.id===pid))setRuns(await api<Run[]>(`/projects/${pid}/runs`))
   else {setPid(next[0]?.id||"");setRuns([])}
 },[pid])
 useEffect(()=>{void session().then(async()=>{setRules(await api<Data[]>("/rules"));setReady(true)}).catch(error)},[])
 useEffect(()=>{if(!ready)return;void refresh().catch(error);const timer=setInterval(()=>void refresh().catch(error),1000);return()=>clearInterval(timer)},[ready,refresh])
 useEffect(()=>{localStorage.setItem("migrator-project",pid);setRuns([])},[pid])
 const project=projects.find(p=>p.id===pid)
 async function addProject(){
   setSaving(true)
   try{const p=await api<Project>("/projects",{name,root,config_path:config});setPid(p.id);setNewOpen(false);setName("");setRoot("");setProjects(prev=>[p,...prev])}catch(e){error(e)}finally{setSaving(false)}
 }
 async function start(command:string,options:Data,preview_id?:string,workflow_step?:number){
   try {const r=await api<Run>(`/projects/${pid}/runs`,{command,options,preview_id,workflow_step});await refresh();return r}catch(e){error(e)}
 }
 const active=runs.find(r=>["running","queued"].includes(r.state))
 const title=navigation.find(([path])=>path===useLocation().pathname)?.[1]||"Odoo Migrator"
 return <Flex minH="100vh" bg="bg.subtle">
 <Box as="aside" w="64" flexShrink={0} bg="bg" borderRightWidth="1px" p="5" display={{base:"none",md:"block"}}><Stack position="sticky" top="5" gap="7"><Box><Heading size="lg">Odoo Migrator</Heading><Text fontSize="sm" color="fg.muted">Local migration workspace</Text></Box><Navigation/><Text fontSize="xs" color="fg.muted">Static analysis · Local files</Text></Stack></Box>
 <Box flex="1" minW="0"><Box as="header" bg="bg" borderBottomWidth="1px" px={{base:"4",md:"8"}} py="4"><HStack gap="4" flexWrap="wrap">
 <Button display={{base:"inline-flex",md:"none"}} variant="outline" onClick={()=>setMobile(true)}>Menu</Button><NativeSelect.Root maxW="72"><NativeSelect.Field aria-label="Current project" value={pid} onChange={e=>setPid(e.target.value)}><option value="" disabled>Select project</option>{projects.map(p=><option key={p.id} value={p.id}>{p.name}</option>)}</NativeSelect.Field><NativeSelect.Indicator/></NativeSelect.Root>
 <Button size="sm" variant="outline" onClick={()=>setNewOpen(true)}>Add project</Button>
 <HStack ml="auto">{active&&<Status value={active.state}/>}<NativeSelect.Root size="sm" maxW="36"><NativeSelect.Field aria-label="Color mode" value={theme||"system"} onChange={e=>setTheme(e.target.value)}><option value="system">System</option><option value="light">Light</option><option value="dark">Dark</option></NativeSelect.Field><NativeSelect.Indicator/></NativeSelect.Root></HStack>
 </HStack></Box>
 <Box as="main" px={{base:"4",md:"8"}} py="8" maxW="8xl" mx="auto"><Stack gap="6">
 <HStack justify="space-between"><Box><Heading size="2xl">{title}</Heading><Text color="fg.muted" mt="1">{project?.name||"Choose a project to get started"}</Text></Box>{project&&title==="Project Settings"&&<Button colorPalette="red" variant="outline" size="sm" onClick={()=>setRemove(true)}>Remove project</Button>}</HStack>
 {message&&<Alert.Root status="error"><Alert.Indicator/><Alert.Content><Alert.Title>Action could not complete</Alert.Title><Alert.Description>{message}</Alert.Description></Alert.Content><Button variant="plain" onClick={()=>setMessage("")}>Dismiss</Button></Alert.Root>}
 {!ready?<Empty>Connecting to your local workspace…</Empty>:!project?<Panel title="Your migration workspace"><Text color="fg.muted">Connect a local addons project, inspect migration findings, and review safe changes before applying them.</Text><SimpleGrid columns={{base:1,md:3}} gap="4">{[["Inspect","Scan Python, XML, JavaScript and manifests."],["Review","Understand findings and compare proposed changes."],["Validate","Check syntax and track what remains."]].map(([a,b])=><Box key={a} p="4" bg="bg.subtle" borderRadius="md"><Heading size="sm">{a}</Heading><Text color="fg.muted" mt="2">{b}</Text></Box>)}</SimpleGrid><Button alignSelf="start" colorPalette="blue" onClick={()=>setNewOpen(true)}>Add your first project</Button></Panel>:
 <Context.Provider value={{project,projects,runs,rules,refresh,error,start}}><Routes>
 <Route path="/" element={<Dashboard/>}/><Route path="/workflow" element={<Workflow/>}/><Route path="/scan" element={<Operation command="scan"/>}/><Route path="/fixes" element={<Operation command="fix"/>}/><Route path="/validation" element={<Operation command="validate"/>}/><Route path="/reports" element={<Reports/>}/><Route path="/settings" element={<Settings/>}/><Route path="/runs" element={<Runs/>}/><Route path="/baselines" element={<Baselines/>}/><Route path="/environment" element={<Environment/>}/><Route path="*" element={<Empty>Page not found. <Link to="/">Return to dashboard</Link></Empty>}/></Routes></Context.Provider>}
 </Stack></Box></Box>
 <Drawer.Root open={mobile} onOpenChange={e=>setMobile(e.open)} placement="start"><Portal><Drawer.Backdrop/><Drawer.Positioner><Drawer.Content><Drawer.Header><Drawer.Title>Odoo Migrator</Drawer.Title></Drawer.Header><Drawer.Body><Navigation close={()=>setMobile(false)}/></Drawer.Body><Drawer.Footer><Button onClick={()=>setMobile(false)}>Close</Button></Drawer.Footer></Drawer.Content></Drawer.Positioner></Portal></Drawer.Root>
 <Dialog.Root open={newOpen} onOpenChange={e=>setNewOpen(e.open)}><Portal><Dialog.Backdrop/><Dialog.Positioner><Dialog.Content><Dialog.Header><Dialog.Title>Add local project</Dialog.Title></Dialog.Header><Dialog.Body><Stack gap="4"><TextField label="Project name" value={name} onChange={setName}/><TextField label="Project folder" value={root} onChange={setRoot} help="Enter an absolute local folder path. Your source files stay in place."/><TextField label="Configuration file" value={config} onChange={setConfig} help="Path relative to the project folder. Existing TOML will be loaded."/>{message&&<Text color="fg.error">{message}</Text>}</Stack></Dialog.Body><Dialog.Footer><Button variant="outline" onClick={()=>setNewOpen(false)}>Cancel</Button><Button colorPalette="blue" disabled={!name.trim()||!root.trim()} loading={saving} onClick={()=>void addProject()}>Add project</Button></Dialog.Footer></Dialog.Content></Dialog.Positioner></Portal></Dialog.Root>
 <Dialog.Root open={remove} onOpenChange={e=>setRemove(e.open)}><Portal><Dialog.Backdrop/><Dialog.Positioner><Dialog.Content><Dialog.Header><Dialog.Title>Remove project from workspace?</Dialog.Title></Dialog.Header><Dialog.Body>Your source files and saved artifacts will remain on disk.</Dialog.Body><Dialog.Footer><Button variant="outline" onClick={()=>setRemove(false)}>Cancel</Button><Button colorPalette="red" onClick={()=>void api("/projects/"+pid,undefined,"DELETE").then(async()=>{setRemove(false);setPid("");await refresh()}).catch(error)}>Remove</Button></Dialog.Footer></Dialog.Content></Dialog.Positioner></Portal></Dialog.Root>
 </Flex>
}
function Dashboard(){
 const {runs,error,project}=useApp()
 const scan=runs.find(r=>r.command==="scan"&&r.state==="completed")
 const [data,setData]=useState<Data>()
 useEffect(()=>{setData(undefined);if(scan)void api<Run>("/runs/"+scan.id).then(r=>setData(r.result?.report)).catch(error)},[scan?.id,project.id])
 const summary=data?.summary||{}
 return <Stack gap="6"><HStack flexWrap="wrap"><Button colorPalette="blue" asChild><Link to="/scan">Start scan</Link></Button><Button variant="outline" asChild><Link to="/workflow">{project.workflow?.step?"Resume workflow":"Start guided workflow"}</Link></Button></HStack>
 <SimpleGrid columns={{base:2,lg:4}} gap="4">{[["confirmed_blockers","Confirmed blockers"],["total_active","Active findings"],["total_waived","Waived findings"],["high_confidence_review","High-confidence review"]].map(([key,label])=><Panel key={key}><Text fontSize="sm" color="fg.muted">{label}</Text><Heading size="3xl">{scan?summary[key]??0:"—"}</Heading></Panel>)}</SimpleGrid>
 <SimpleGrid columns={{base:1,lg:2}} gap="4"><Panel title="Migration overview">{scan?<><Text>Odoo {data?.migration?.from} → {data?.migration?.to}</Text><Text color="fg.muted">Last scan: {new Date(scan.created_at).toLocaleString()}</Text><Text color="fg.muted">Target coverage: {data?.target_index_coverage||"unknown"}</Text><Text fontSize="sm">Findings are static analysis results, not a guarantee of runtime compatibility.</Text></>:<Empty>Run your first scan to see a migration overview.</Empty>}</Panel>
 <Panel title="Environment readiness">{["doctor","index","validate"].map(cmd=>{const r=runs.find(r=>r.command===cmd);return <HStack key={cmd} justify="space-between"><Text textTransform="capitalize">{cmd}</Text>{r?<Status value={r.state}/>:<Text color="fg.muted">Not run</Text>}</HStack>})}<Button variant="outline" asChild alignSelf="start"><Link to="/environment">Inspect environment</Link></Button></Panel></SimpleGrid>
 <Panel title="Recent operations">{runs.length?<RunList runs={runs.slice(0,6)}/>:<Empty>Your operations will appear here.</Empty>}</Panel></Stack>
}
function RunList({runs,onSelect}: {runs:Run[];onSelect?:(r:Run)=>void}){
 const {refresh,error}=useApp()
 return <Table.ScrollArea><Table.Root size="sm"><Table.Header><Table.Row>{["Operation","Started","Status","Exit",""].map(s=><Table.ColumnHeader key={s}>{s}</Table.ColumnHeader>)}</Table.Row></Table.Header><Table.Body>{runs.map(r=><Table.Row key={r.id}><Table.Cell>{r.command}</Table.Cell><Table.Cell>{new Date(r.created_at).toLocaleString()}</Table.Cell><Table.Cell><Status value={r.state}/></Table.Cell><Table.Cell>{r.exit_code??"—"}</Table.Cell><Table.Cell><HStack>{onSelect?<Button size="xs" variant="outline" onClick={()=>onSelect(r)}>View</Button>:<Button size="xs" asChild variant="outline"><Link to="/runs">View runs</Link></Button>}{r.state==="queued"&&<Button size="xs" variant="ghost" onClick={()=>void api("/runs/"+r.id,undefined,"DELETE").then(refresh).catch(error)}>Cancel</Button>}</HStack></Table.Cell></Table.Row>)}</Table.Body></Table.Root></Table.ScrollArea>
}
function Runs(){
 const {runs,rules,error,project}=useApp()
 const [selected,setSelected]=useState(""),[detail,setDetail]=useState<Run>()
 const state=runs.find(r=>r.id===selected)?.state
 useEffect(()=>{setSelected("");setDetail(undefined)},[project.id])
 useEffect(()=>{if(!selected)return;const load=()=>api<Run>("/runs/"+selected).then(setDetail).catch(error);void load();const t=setInterval(()=>{if(["queued","running"].includes(state||""))void load()},1000);return()=>clearInterval(t)},[selected,state])
 return <Stack gap="5"><Panel title="Operation history">{runs.length?<RunList runs={runs} onSelect={r=>setSelected(r.id)}/>:<Empty>No operations yet.</Empty>}</Panel>{detail&&<RunView run={detail} rules={rules}/>}</Stack>
}
function Environment(){return <Tabs.Root defaultValue="doctor" lazyMount unmountOnExit><Tabs.List><Tabs.Trigger value="doctor">Doctor</Tabs.Trigger><Tabs.Trigger value="index">Target Index</Tabs.Trigger><Tabs.Trigger value="rules">Rule Reference</Tabs.Trigger></Tabs.List><Tabs.Content value="doctor"><Operation command="doctor"/></Tabs.Content><Tabs.Content value="index"><Operation command="index"/></Tabs.Content><Tabs.Content value="rules"><Operation command="explain"/></Tabs.Content></Tabs.Root>}
function Baselines(){
 const {project,error}=useApp()
 const [path,setPath]=useState(""),[baseline,setBaseline]=useState<Data>()
 return <Stack gap="5"><Operation command="baseline"/><Panel title="Inspect a baseline"><PathField pid={project.id} label="Baseline path" value={path} onChange={setPath}/><Button alignSelf="start" variant="outline" disabled={!path} onClick={()=>void api(`/projects/${project.id}/baseline?path=${encodeURIComponent(path)}`).then(setBaseline).catch(error)}>Open baseline</Button>{baseline&&<DataTable rows={baseline.entries} columns={[["rule_id","Rule"],["file_path","File"],["reason","Reason"]]}/>}<Button asChild variant="plain" alignSelf="start"><Link to="/scan">Use a baseline in a scan</Link></Button></Panel></Stack>
}
