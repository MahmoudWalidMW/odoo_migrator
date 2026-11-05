import { Button, HStack, Stack, Steps, Text } from "@chakra-ui/react"
import { Link } from "react-router-dom"
import { api } from "./api"
import { useApp } from "./context"
import { Panel } from "./ui"
import { Settings } from "./Settings"
import { Operation } from "./Operations"
import { Reports } from "./Reports"
const titles=["Configure","Doctor","Target Index","Scan","Review & Fix","Validate","Final Report"]
export function Workflow() {
 const {project,error,refresh}=useApp()
 const step=project.workflow?.step||0
 async function move(next:number,skip=false){try {await api(`/projects/${project.id}/workflow`,{step:next,skip_fix:skip},"PUT");await refresh()}catch(e){error(e)}}
 return <Stack gap="5"><Panel title="Guided migration workflow"><Text color="fg.muted">Work at your own pace. Each step saves its result; you decide when to continue.</Text>
 <Steps.Root count={7} step={step} size="sm"><Steps.List flexWrap="wrap" gap="3">{titles.map((title,index)=><Steps.Item key={title} index={index}><Steps.Indicator/><Steps.Title display={{base:"none",lg:"block"}}>{title}</Steps.Title><Steps.Separator/></Steps.Item>)}</Steps.List></Steps.Root>
 <HStack justify="space-between"><Button variant="outline" disabled={step===0} onClick={()=>void move(step-1)}>Back</Button><Text>{step<7?titles[step]:"Review complete"}</Text><HStack>{step===4&&<Button variant="outline" onClick={()=>void move(5,true)}>Skip applying fixes</Button>}<Button disabled={step===7} onClick={()=>void move(step+1)}>Next</Button></HStack></HStack>
 </Panel>
 {step===0&&<Settings/>}
 {step>=1&&step<=6&&<Operation key={step} command={["","doctor","index","scan","fix","validate","scan"][step]} workflowStep={step} title={step===6?"Final scan after review":undefined}/>}
 {step===6&&<Reports/>}
 {step===7&&<Panel title="Workflow review complete"><Text>Your reports are saved. Remaining blockers and validation findings still require attention; this is not a guarantee of Odoo runtime compatibility.</Text><Button asChild alignSelf="start" colorPalette="blue"><Link to="/reports">Review and compare reports</Link></Button><Button alignSelf="start" variant="outline" onClick={()=>void move(0)}>Start another workflow</Button></Panel>}
 </Stack>
}
