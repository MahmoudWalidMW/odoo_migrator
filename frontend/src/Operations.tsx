import { useEffect, useState } from "react"
import { Box, Button, Checkbox, Collapsible, Dialog, Heading, HStack, Portal, SimpleGrid, Stack, Text } from "@chakra-ui/react"
import { api, lines, type Data, type Run } from "./api"
import { useApp } from "./context"
import { Empty, Panel, PathField, SelectField, TextField } from "./ui"
import { RunView } from "./RunView"

export function Toggle({label,value,onChange}: {label:string;value:boolean;onChange:(v:boolean)=>void}) {
 return <Checkbox.Root checked={value} onCheckedChange={e=>onChange(e.checked===true)}><Checkbox.HiddenInput/><Checkbox.Control/><Checkbox.Label>{label}</Checkbox.Label></Checkbox.Root>
}
export function Operation({command, workflowStep, title}: {command:string; workflowStep?:number; title?:string}) {
 const {project,runs,rules,start,error}=useApp()
 const [options,setOptions]=useState<Data>({}),[selected,setSelected]=useState(""),[detail,setDetail]=useState<Run>(),[busy,setBusy]=useState(false),[confirm,setConfirm]=useState(false)
 const relevant=runs.filter(r=>r.command===command)
 const id=selected||relevant[0]?.id
 const state=relevant.find(r=>r.id===id)?.state
 const set=(key:string,value:unknown)=>setOptions(v=>({...v,[key]:value}))
 useEffect(()=>{setOptions({});setSelected("");setDetail(undefined)},[project.id,command])
 useEffect(()=>{
   if(!id){setDetail(undefined);return}
   let live=true
   const load=()=>api<Run>("/runs/"+id).then(r=>{if(live)setDetail(r)}).catch(error)
   void load()
   const timer=setInterval(()=>{if(state==="queued"||state==="running")void load()},1000)
   return ()=>{live=false;clearInterval(timer)}
 },[id,state,project.id])
 async function launch(mode?:string){
   setBusy(true)
   try{
     let opts={...options}
     let previewId: string|undefined
     if(command==="fix"){
       if(mode==="safe"){
         if(!detail)return
         // Apply the exact reviewed selection, not current form edits.
         opts={...detail.options, safe:true,propose:false,allow_dirty:!!options.allow_dirty,backup_dir:options.backup_dir||undefined}
         previewId=detail.id
       }else opts={...opts,propose:true,safe:false}
     }
     const run=await start(command,opts,previewId,workflowStep)
     if(run)setSelected(run.id)
     setConfirm(false)
   }finally{setBusy(false)}
 }
 const text=(key:string,label:string,help?:string,multiline=false)=><TextField label={label} value={Array.isArray(options[key])?options[key].join("\n"):String(options[key]??"")} onChange={v=>set(key,multiline?lines(v):v)} help={help} multiline={multiline}/>
 const path=(key:string,label:string,help?:string)=><PathField pid={project.id} label={label} value={options[key]||""} onChange={v=>set(key,v)} help={help}/>
 const advanced=command!=="explain"&&command!=="report"
 return <Stack gap="5"><Panel title={title||({scan:"Scan your addons",fix:"Review and apply safe fixes",validate:"Validate project",doctor:"Environment health",index:"Target source index",baseline:"Create a baseline",report:"Open a saved report",explain:"Explain a migration rule"} as Data)[command]}>
   {command==="scan"&&<SimpleGrid columns={{base:1,md:2}} gap="4">{path("baseline","Baseline file (optional)")}<SelectField label="Fail-on threshold" value={options.fail_on||"confirmed"} onChange={v=>set("fail_on",v)} options={[["confirmed","Confirmed blockers"],["high","High confidence"],["review","Any review finding"]]}/>{path("output_file","JSON output (optional)")}</SimpleGrid>}
   {command==="fix"&&<><Text color="fg.muted">Preview first. Only allowlisted mechanical fixes can be applied. Python field states require manual migration.</Text>{path("target_path","Target module or directory (optional)")}
     <SimpleGrid columns={{base:1,md:2}} gap="4">{text("files","Selected file paths","One path per line. Empty means all files in the target.",true)}{text("rules","Selected rule IDs","One rule per line. Empty means all active rules.",true)}</SimpleGrid>
     {detail?.result?.diffs?.length>0&&<Box><Text fontWeight="medium" mb="2">Quick selection from this preview</Text><Stack gap="2">{detail?.result?.diffs.map((d:Data)=><Toggle key={d.file_path} label={d.file_path} value={(options.files||[]).includes(d.file_path)} onChange={on=>set("files",on?[...(options.files||[]),d.file_path]:(options.files||[]).filter((p:string)=>p!==d.file_path))}/>)}</Stack><Text fontSize="sm" color="fg.muted" mt="2">Generate a new preview after changing the selection.</Text></Box>}
     <Collapsible.Root><Collapsible.Trigger asChild><Button variant="plain">Apply options</Button></Collapsible.Trigger><Collapsible.Content><Stack gap="4" pt="3">{path("backup_dir","Backup directory (optional)")}<Toggle label="Allow an uncommitted Git working tree for this application" value={!!options.allow_dirty} onChange={v=>set("allow_dirty",v)}/></Stack></Collapsible.Content></Collapsible.Root></>}
   {command==="validate"&&<Toggle label="Check idempotence (no safe fixes remain)" value={!!options.idempotence} onChange={v=>set("idempotence",v)}/>}
   {command==="index"&&<Stack gap="4">{path("cache_path","Index cache path (optional)","Default: .odoo-migrator/cache/target-v19-index.json")}<Toggle label="Force a complete index rebuild" value={!!options.force} onChange={v=>set("force",v)}/></Stack>}
   {command==="baseline"&&<Stack gap="4">{path("output","Baseline output","Default: .odoo-migrator/baseline.json")}{text("reason","Waiver reason","Required for blocker and high-confidence findings.")}<Toggle label="Overwrite an existing baseline" value={!!options.force} onChange={v=>set("force",v)}/></Stack>}
   {command==="report"&&path("input_file","Report JSON path")}
   {command==="explain"&&<SelectField label="Rule" value={options.rule_id||""} onChange={v=>set("rule_id",v)} options={[["","Select a rule"],...rules.map(r=>[r.rule_id,r.rule_id+" · "+r.title] as [string,string])]}/>}
   {advanced&&<Collapsible.Root><Collapsible.Trigger asChild><Button variant="plain">Temporary configuration overrides</Button></Collapsible.Trigger><Collapsible.Content><Stack gap="4" pt="4"><Text color="fg.muted">These values affect this operation only.</Text>{path("config","Configuration file (optional)")}
     {command!=="index"&&text("addons_paths","Addons paths","One path per line.",true)}
     <SimpleGrid columns={{base:1,md:2}} gap="4">{path("community_path","Community source (optional)")}{path("enterprise_path","Enterprise source (optional)")}</SimpleGrid>
     {!["doctor","index"].includes(command)&&<SimpleGrid columns={2} gap="4"><TextField label="From version override" type="number" value={String(options.from_version||"")} onChange={v=>set("from_version",v?Number(v):undefined)}/><TextField label="To version override" type="number" value={String(options.to_version||"")} onChange={v=>set("to_version",v?Number(v):undefined)}/></SimpleGrid>}
   </Stack></Collapsible.Content></Collapsible.Root>}
   <HStack flexWrap="wrap"><Button colorPalette="blue" loading={busy} onClick={()=>void launch()}>{command==="fix"?"Generate preview":"Run "+command}</Button>
   {command==="fix"&&<Button disabled={busy||!detail?.options.propose||detail.state!=="completed"||detail.applied||!detail.result?.diffs?.length} onClick={()=>setConfirm(true)}>Apply reviewed preview</Button>}</HStack>
 </Panel>
 {relevant.length>0&&<SelectField label="Operation results" value={id||""} onChange={setSelected} options={relevant.map(r=>[r.id,new Date(r.created_at).toLocaleString()+" · "+r.state])}/>}
 {detail?<RunView run={detail} rules={rules}/>:<Empty>No {command} operations yet.</Empty>}
 <Dialog.Root open={confirm} onOpenChange={e=>setConfirm(e.open)} size="lg"><Portal><Dialog.Backdrop/><Dialog.Positioner><Dialog.Content><Dialog.Header><Dialog.Title>Apply reviewed fixes</Dialog.Title></Dialog.Header><Dialog.Body><Stack gap="4">
 <Text>This writes the exact reviewed selection. A new preview is required if source files or configuration changed.</Text><Heading size="sm">{detail?.result?.diffs?.length||0} files · {detail?.result?.accounting?.patches_proposed||0} patches</Heading>
 {detail?.result?.diffs?.map((d:Data)=><Text key={d.file_path} wordBreak="break-all">{d.file_path}</Text>)}
 <Text>Rules: {Array.from(new Set((detail?.result?.results||[]).filter((r:Data)=>r.status==="applied").map((r:Data)=>r.rule_id))).join(", ")}</Text>
 <Text>Backup: {options.backup_dir||"No backup directory selected"}</Text><Text>Allow dirty worktree: {options.allow_dirty?"Yes":"No"}</Text>
 </Stack></Dialog.Body><Dialog.Footer><Button variant="outline" onClick={()=>setConfirm(false)}>Cancel</Button><Button colorPalette="blue" loading={busy} onClick={()=>{void launch("safe");set("allow_dirty",false)}}>Apply fixes</Button></Dialog.Footer></Dialog.Content></Dialog.Positioner></Portal></Dialog.Root>
 </Stack>
}
