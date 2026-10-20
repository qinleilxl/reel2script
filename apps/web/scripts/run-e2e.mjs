import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

if (process.env.R2S_RUN_E2E !== '1') {
  console.log('SKIPPED: live E2E requires R2S_RUN_E2E=1 and your own isolated test services. See docs/development.md.');
  process.exit(0);
}
const cli = fileURLToPath(new URL('../node_modules/@playwright/test/cli.js', import.meta.url));
const result = spawnSync(process.execPath, [cli, 'test', ...process.argv.slice(2)], { stdio: 'inherit' });
if (result.error) console.error(result.error.message);
process.exit(result.status ?? 1);
