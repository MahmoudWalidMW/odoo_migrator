import { useEffect, useState } from "react"
import { Button, HStack, SimpleGrid, Stack, Text } from "@chakra-ui/react"
import { api, type Data, lines } from "./api"
import { useApp } from "./context"
import { Panel, PathField, TextField } from "./ui"
import { Toggle } from "./Operations"
export function Settings() {
 const {project,error,refresh}=useApp()
 const [data,setData]=useState<Data>(),[name,setName]=useState(project.name),[root,setRoot]=useState(project.root),[configPath,setConfigPath]=useState(project.config_path),[saved,setSaved]=useState(false),[busy,setBusy]=useState(false)
 useEffect(()=>{setName(project.name);setRoot(project.root);setConfigPath(project.config_path);void api(`/projects/${project.id}/settings`).then(setData).catch(error)},[project.id])
 if(!data)return <Text>Loading settings…</Text>
 const cfg=data.config
 function update(section:string,key:string,value:unknown){setSaved(false);setData(d=>({...d,config:{...d!.config,[section]:{...d!.config[section],[key]:value}}}))}
 async function save(){setBusy(true);try {
   let expected=data!.text
   if(name!==project.name||root!==project.root||configPath!==project.config_path) {
     await api(`/projects/${project.id}`,{name,root,config_path:configPath},"PATCH")
     expected=(await api<Data>(`/projects/${project.id}/settings`)).text
   }
   setData(await api(`/projects/${project.id}/settings`,{config:cfg,expected_text:expected},"PUT"));setSaved(true);await refresh()}catch(e){error(e)}finally{setBusy(false)}}
 return <Stack gap="5"><Panel title="Project settings"><SimpleGrid columns={{base:1,md:2}} gap="4"><TextField label="Project name" value={name} onChange={setName}/><TextField label="Project folder" value={root} onChange={setRoot}/></SimpleGrid><TextField label="Configuration file within project" value={configPath} onChange={setConfigPath}/><Text fontSize="sm">Current configuration: {data.path}</Text>
 <PathField pid={project.id} label="Addons directory to add" value="" onChange={v=>update("project","addons_paths",[...cfg.project.addons_paths.filter((x:string)=>x!=="./custom_addons"),v])}/>
 <TextField label="Addons paths" value={cfg.project.addons_paths.join("\n")} onChange={v=>update("project","addons_paths",lines(v))} multiline help="One local path per line. Relative paths use the project folder."/>
 <SimpleGrid columns={{base:1,md:2}} gap="4"><TextField label="Source Odoo version" type="number" value={String(cfg.migration.from_version)} onChange={v=>update("migration","from_version",Number(v))}/><TextField label="Target Odoo version" type="number" value={String(cfg.migration.to_version)} onChange={v=>update("migration","to_version",Number(v))}/></SimpleGrid>
 <PathField pid={project.id} label="Community source" value={cfg.target.community_path||""} onChange={v=>update("target","community_path",v)}/>
 <PathField pid={project.id} label="Enterprise source (optional)" value={cfg.target.enterprise_path||""} onChange={v=>update("target","enterprise_path",v||null)}/>
 <SimpleGrid columns={{base:1,md:2}} gap="4">{Object.keys(cfg.scan).map(key=><Toggle key={key} label={key.replaceAll("_"," ")} value={cfg.scan[key]} onChange={v=>update("scan",key,v)}/>)}</SimpleGrid>
 <PathField pid={project.id} label="JSON report output" value={cfg.output.json_report} onChange={v=>update("output","json_report",v)}/>
 <Text fontSize="sm" color="fg.muted">Saving preserves TOML comments and resets workflow progress. Existing reports remain available.</Text>
 <HStack><Button colorPalette="blue" loading={busy} onClick={()=>void save()}>Save settings</Button>{saved&&<Text color="fg.success">Settings saved</Text>}</HStack>
 </Panel></Stack>
}
