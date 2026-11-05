import { defineConfig } from "@playwright/test"
import { mkdtempSync, mkdirSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
const root=process.env.MIGRATOR_E2E_ROOT || mkdtempSync(join(tmpdir(),"migrator-e2e-"))
process.env.MIGRATOR_E2E_ROOT=root
const project=join(root,"project")
mkdirSync(join(project,"addons","sample"),{recursive:true})
mkdirSync(join(project,"community","base"),{recursive:true})
writeFileSync(join(project,"community","base","__manifest__.py"),"{'name':'Base','version':'19.0.1.0.0'}")
writeFileSync(join(project,"addons","sample","__manifest__.py"),"{'name':'Sample','version':'19.0.1.0.0'}")
writeFileSync(join(project,"addons","sample","views.xml"),"<odoo>\n<record id='v' model='ir.ui.view'>\n<field name='arch' type='xml'>\n<tree><field name='name'/></tree>\n</field>\n</record>\n</odoo>\n")
writeFileSync(join(project,"odoo-migrator.toml"),'[project]\naddons_paths=["./addons"]\n[target]\ncommunity_path="./community"\n')
export default defineConfig({
 testDir:"./e2e",workers:1,timeout:60000,
 use:{baseURL:"http://127.0.0.1:8876",headless:true,viewport:{width:1440,height:1000},
  launchOptions:process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH?{executablePath:process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH}:{}},
 webServer:{command:`../.venv/bin/python -m odoo_migrator.cli web --no-open --port 8876 --data-dir "${join(root,"data")}"`,url:"http://127.0.0.1:8876",reuseExistingServer:false,timeout:30000},
})
