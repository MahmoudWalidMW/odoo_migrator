import { createContext, useContext } from "react"
import { type Project, type Run, type Data } from "./api"
export type AppContext = {
  project:Project; projects:Project[]; runs:Run[]; rules:Data[];
  refresh:()=>Promise<void>; error:(e:unknown)=>void;
  start:(command:string,options:Data,previewId?:string,workflowStep?:number)=>Promise<Run|undefined>;
  cancel:(rid:string)=>Promise<void>;
}
export const Context=createContext<AppContext>(null as unknown as AppContext)
export const useApp=()=>useContext(Context)
