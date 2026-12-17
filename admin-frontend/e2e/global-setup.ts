import { execFileSync } from 'node:child_process'
import path from 'node:path'

/**
 * Prepare the deterministic QA database before the browser tests run.
 *
 * The script writes directly to the configured database and storage root, so
 * it works whether the disposable server is started by Playwright's webServer
 * or by an external CI step. Set ARV_E2E_SKIP_SEED=true when the CI workflow
 * has already executed the seed step.
 */
export default async function globalSetup(): Promise<void> {
  if (process.env.ARV_E2E_SKIP_SEED === 'true') return
  const repoRoot = path.resolve(process.cwd(), '..')
  const python =
    process.env.ARV_E2E_PYTHON || (process.platform === 'win32' ? 'python' : 'python3')
  const script = path.join(repoRoot, 'scripts', 'testing', 'seed_e2e.py')
  execFileSync(python, [script], {
    cwd: repoRoot,
    stdio: 'inherit',
    env: { ...process.env },
  })
}
