import { useState } from "react"
import { diffWordsWithSpace } from "diff"
import { Box, Code, NativeSelect, Span, Stack, Table, Text } from "@chakra-ui/react"
import { type Data } from "./api"
import { Panel } from "./ui"

export function diffRows(diff: string) {
  let oldLine=0, newLine=0
  return diff.split("\n").filter((line,index,all)=> index < all.length-1 || line !== "").map(line=>{
    const match=line.match(/^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@/)
    if(match) {oldLine=Number(match[1]);newLine=Number(match[2]);return {text:line,type:"header",old:"",next:""}}
    if(line.startsWith("---")||line.startsWith("+++")) return {text:line,type:"header",old:"",next:""}
    if(line.startsWith("-"))return {text:line,type:"removed",old:String(oldLine++),next:""}
    if(line.startsWith("+"))return {text:line,type:"added",old:"",next:String(newLine++)}
    if(line.startsWith(" "))return {text:line,type:"context",old:String(oldLine++),next:String(newLine++)}
    return {text:line,type:"header",old:"",next:""}
  })
}
function highlight(text:string, other:string|undefined, added:boolean) {
  if(!other) return text
  return diffWordsWithSpace(added?other:text, added?text:other).filter(p=>added?!p.removed:!p.added).map((part,i)=>
    <Span key={i} bg={(added?part.added:part.removed) ? (added?"green.muted":"red.muted") : undefined} fontWeight={(part.added||part.removed)?"bold":undefined}>{part.value}</Span>)
}
export function DiffView({items}: {items:Data[]}) {
  const [mode,setMode]=useState("unified")
  return <Stack gap="4"><NativeSelect.Root maxW="60"><NativeSelect.Field aria-label="Diff display" value={mode} onChange={e=>setMode(e.target.value)}><option value="unified">Unified diff</option><option value="split">Side-by-side</option></NativeSelect.Field><NativeSelect.Indicator/></NativeSelect.Root>
    {items.map(item=>{
      const rows=diffRows(item.diff)
      const paired: {left?: typeof rows[number]; right?: typeof rows[number]}[]=[]
      for(let i=0;i<rows.length;i++){
        const row=rows[i]
        if(row.type==="removed"){
          const removed=[];while(i<rows.length&&rows[i].type==="removed")removed.push(rows[i++])
          const added=[];while(i<rows.length&&rows[i].type==="added")added.push(rows[i++])
          i--
          for(let j=0;j<Math.max(removed.length,added.length);j++)paired.push({left:removed[j],right:added[j]})
        } else if(row.type==="added")paired.push({right:row})
        else paired.push({left:row,right:row})
      }
      return <Panel key={item.file_path} title={item.file_path}><Table.ScrollArea><Table.Root size="sm" fontFamily="mono"><Table.Body>
        {mode==="unified" ? paired.flatMap((pair,i)=>{
          const entries=pair.left?.type==="context"||pair.left?.type==="header"?[pair.left]:[pair.left,pair.right].filter(Boolean)
          return entries.map((row,j)=>row&&<Table.Row key={`${i}-${j}`} bg={row.type==="removed"?"red.subtle":row.type==="added"?"green.subtle":"bg"}><Table.Cell color="fg.muted" w="12">{row.old}</Table.Cell><Table.Cell color="fg.muted" w="12">{row.next}</Table.Cell><Table.Cell whiteSpace="pre">{row.type==="removed"||row.type==="added"?<>{row.text[0]}{highlight(row.text.slice(1), (row.type==="added"?pair.left:pair.right)?.text.slice(1),row.type==="added")}</>:row.text}</Table.Cell></Table.Row>)
        }):paired.map((pair,i)=><Table.Row key={i}>{(["left","right"] as const).map(side=>{
          const row=pair[side], other=pair[side==="left"?"right":"left"]
          return <Table.Cell key={side} bg={row?.type==="removed"?"red.subtle":row?.type==="added"?"green.subtle":"bg"} verticalAlign="top" whiteSpace="pre"><Span color="fg.muted" mr="4">{side==="left"?row?.old:row?.next}</Span>{row && (row.type==="removed"||row.type==="added"?<>{row.text[0]}{highlight(row.text.slice(1),other?.text.slice(1),side==="right")}</>:row.text)}</Table.Cell>
        })}</Table.Row>)}
      </Table.Body></Table.Root></Table.ScrollArea><Box><Code>{item.original_digest}</Code><Text color="fg.muted" fontSize="xs">Source fingerprint at preview time</Text></Box></Panel>
    })}
  </Stack>
}
