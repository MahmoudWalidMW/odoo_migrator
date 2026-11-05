import { useState, type ReactNode } from "react"
import { Badge, Box, Button, Card, Dialog, Field, Heading, HStack, Input, NativeSelect, Portal, Stack, Table, Text, Textarea } from "@chakra-ui/react"
import { api, type Data } from "./api"

export function Panel({title, children, actions}: {title?: string; children: ReactNode; actions?: ReactNode}) {
  return <Card.Root><Card.Body gap="4">{title && <HStack justify="space-between" flexWrap="wrap"><Heading size="md">{title}</Heading>{actions}</HStack>}{children}</Card.Body></Card.Root>
}
export function Empty({children}: {children: ReactNode}) { return <Box py="10" textAlign="center"><Text color="fg.muted">{children}</Text></Box> }
export function Status({value}: {value: string}) {
  const palette = ["completed","applied","passed"].includes(value) ? "green" : ["failed","error","blocker","interrupted"].includes(value) ? "red" : ["queued","running","manual","waived"].includes(value) ? "orange" : "gray"
  return <Badge colorPalette={palette}>{value.replaceAll("_", " ")}</Badge>
}
export function TextField({label, value, onChange, help, multiline=false, type="text"}: {label:string; value:string; onChange:(v:string)=>void; help?:string; multiline?:boolean; type?:string}) {
  return <Field.Root><Field.Label>{label}</Field.Label>{multiline ? <Textarea value={value} onChange={e=>onChange(e.target.value)} rows={3}/> : <Input type={type} value={value} onChange={e=>onChange(e.target.value)}/>} {help && <Field.HelperText>{help}</Field.HelperText>}</Field.Root>
}
export function SelectField({label, value, onChange, options}: {label:string; value:string; onChange:(v:string)=>void; options: [string,string][]}) {
  return <Field.Root><Field.Label>{label}</Field.Label><NativeSelect.Root><NativeSelect.Field value={value} onChange={e=>onChange(e.target.value)} aria-label={label}>{options.map(([v,l])=><option key={v} value={v}>{l}</option>)}</NativeSelect.Field><NativeSelect.Indicator/></NativeSelect.Root></Field.Root>
}
export function DataTable({rows, columns}: {rows: Data[]; columns: [string,string][]}) {
  return <Table.ScrollArea overflowX="auto"><Table.Root size="sm" striped minW="600px"><Table.Header><Table.Row>{columns.map(([key,label])=><Table.ColumnHeader key={key}>{label}</Table.ColumnHeader>)}</Table.Row></Table.Header><Table.Body>{rows.map((row,index)=><Table.Row key={index}>{columns.map(([key])=><Table.Cell key={key} whiteSpace="pre-wrap">{typeof row[key] === "object" ? JSON.stringify(row[key]) : String(row[key] ?? "—")}</Table.Cell>)}</Table.Row>)}</Table.Body></Table.Root></Table.ScrollArea>
}
export function PathField({pid,label,value,onChange,help}: {pid:string;label:string;value:string;onChange:(v:string)=>void;help?:string}) {
  const [open,setOpen]=useState(false), [folder,setFolder]=useState<Data>(), [error,setError]=useState("")
  async function browse(path:string) {try {setFolder(await api(`/projects/${pid}/browse?path=${encodeURIComponent(path)}`)); setError("")}catch(e){setError(String(e))}}
  return <Stack gap="2"><HStack align="end"><Box flex="1"><TextField label={label} value={value} onChange={onChange} help={help}/></Box><Button variant="outline" onClick={()=>{setOpen(true); void browse(value)}}>Browse</Button></HStack>
    <Dialog.Root open={open} onOpenChange={e=>setOpen(e.open)} size="lg"><Portal><Dialog.Backdrop/><Dialog.Positioner><Dialog.Content><Dialog.Header><Dialog.Title>Choose a local path</Dialog.Title></Dialog.Header><Dialog.Body><Stack gap="3">
      {error && <Text color="fg.error">{error}</Text>}<Text wordBreak="break-all">{folder?.path}</Text>
      <HStack><Button disabled={!folder?.parent} variant="outline" onClick={()=>void browse(folder?.parent)}>Up</Button><Button onClick={()=>{onChange(folder?.path);setOpen(false)}} disabled={!folder}>Use this folder</Button></HStack>
      <Stack maxH="96" overflowY="auto">{folder?.entries.map((entry:Data)=><Button key={entry.path} variant="ghost" justifyContent="start" onClick={()=>{if(entry.directory)void browse(entry.path);else {onChange(entry.path);setOpen(false)}}}>{entry.directory ? "Folder · " : "File · "}{entry.name}</Button>)}</Stack>
    </Stack></Dialog.Body><Dialog.Footer><Button variant="outline" onClick={()=>setOpen(false)}>Close</Button></Dialog.Footer></Dialog.Content></Dialog.Positioner></Portal></Dialog.Root>
  </Stack>
}
