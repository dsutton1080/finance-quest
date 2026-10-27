import { mkdtempSync, writeFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { spawnSync } from 'node:child_process';
const output=mkdtempSync(join(tmpdir(),'fq-ui-tests-'));
try {
  writeFileSync(join(output,'package.json'),'{"type":"module"}');
  const compile=spawnSync(process.execPath,['node_modules/typescript/bin/tsc','src/lib/dates.ts','src/lib/flow.ts','src/lib/settings.ts','src/lib/dashboard.ts','src/lib/pages.ts','src/lib/display.ts','src/lib/askViewport.ts','--target','ES2022','--module','NodeNext','--moduleResolution','NodeNext','--skipLibCheck','--outDir',output],{stdio:'inherit'});
  if(compile.status)process.exitCode=compile.status;
  else process.exitCode=spawnSync(process.execPath,['--test','tests/mobile.test.mjs'],{stdio:'inherit',env:{...process.env,FQ_HELPERS_DIR:output}}).status??1;
} finally {rmSync(output,{recursive:true,force:true});}
