import fs from 'node:fs'
import { Miniflare } from 'miniflare'

export type D1MigrationTestDatabase = Pick<D1Database, 'exec' | 'prepare' | 'batch'> & {
  assets: R2Bucket
  database: D1Database
  dispose: () => Promise<void>
}

export async function executeD1SqlScript(db: Pick<D1Database, 'prepare'>, sql: string): Promise<void> {
  for (const statement of splitSqlStatements(sql)) {
    await db.prepare(statement).run()
  }
}

export async function createD1MigrationTestDatabase(): Promise<D1MigrationTestDatabase> {
  const miniflare = new Miniflare({
    modules: true,
    script: 'export default { fetch() { return new Response("ok") } }',
    d1Databases: ['DB'],
    r2Buckets: ['ASSETS'],
  })
  const db = await miniflare.getD1Database('DB')

  return {
    exec: db.exec.bind(db),
    prepare: db.prepare.bind(db),
    batch: db.batch.bind(db),
    database: db as unknown as D1Database,
    assets: await miniflare.getR2Bucket('ASSETS') as unknown as R2Bucket,
    dispose: () => miniflare.dispose(),
  }
}

export async function applyWorkflowMigrations(db: D1MigrationTestDatabase): Promise<void> {
  for (const migration of [
    '0001_init', '0002_prompt_excel_fields', '0003_generation_jobs', '0004_image_resources',
    '0005_material_test_data', '0006_dispatch_job_cancel_requested', '0007_direct_cloud_generation_tracking',
    '0008_task_machine_uniqueness_and_runtime', '0009_asset_upload_and_review_revision', '0010_direct_generation_slots',
    '0011_prompt_draft_revision', '0012_direct_generation_worker_lease', '0013_tmall_submit_checkpoints',
  ]) {
    // Keep migration order, but avoid a separate Miniflare round trip per statement.
    const sql = fs.readFileSync(`migrations/${migration}.sql`, 'utf8')
    await db.batch(splitSqlStatements(sql).map(statement => db.prepare(statement)))
  }
}

function splitSqlStatements(sql: string): string[] {
  return (sql.match(/\s*CREATE TRIGGER[\s\S]+?\bEND;|[^;]+;/gi) ?? [])
    .map(statement => statement.trim())
    .filter(Boolean)
}
