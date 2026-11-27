// Acceptance probe mounted only in the isolated Harness profile.
import assert from 'node:assert/strict'
import { createHash, randomUUID } from 'node:crypto'
import { readFileSync, writeFileSync } from 'node:fs'
import { setTimeout } from 'node:timers/promises'

export const name = 'nprdda-pre-check'
export const inject = ['tools']

const prefix = 'mcp__nprdda_pre__'
const names = ['draw_slope', 'revise_model', 'get_job_status']

function jobResult(result) {
  assert.equal(result.isError, false, JSON.stringify(result.content))
  return result.value.structuredContent
}

function sha(path) {
  return createHash('sha256').update(readFileSync(path)).digest('hex')
}

async function check(ctx, config) {
  const deadline = Date.now() + 30_000
  while (!names.every(name => ctx.tools.get(prefix + name))) {
    if (Date.now() > deadline) throw new Error('Harness did not register all three tools')
    await setTimeout(150)
  }
  const call = (name, args) => ctx.tools.execute({
    name: prefix + name,
    arguments: args,
    callId: randomUUID(),
    signal: AbortSignal.timeout(245_000),
  })

  const invalidId = await call('get_job_status', { job_id: 'invalid' })
  assert.equal(invalidId.isError, true)
  const request = {
    height: 12, angle: 55, platform_width: 4,
    length_unit: 'm', angle_unit: 'deg', output_name: 'dsh-rock-slope-A-55deg',
  }
  const rejected = await call('draw_slope', { ...request, angle: 90 })
  assert.equal(rejected.isError, true)
  const report = { tools: names.map(name => prefix + name), invalid_angle_rejected: true }
  if (!config.runNative) return report

  const a = jobResult(await call('draw_slope', request))
  assert.equal(a.status, 'geometry_verified', JSON.stringify(a.error))
  const originalHash = sha(a.files.model)
  const b = jobResult(await call('revise_model', {
    model_id: a.job_id, angle: 50, angle_unit: 'deg', output_name: 'dsh-rock-slope-B-50deg',
  }))
  assert.equal(b.status, 'geometry_verified', JSON.stringify(b.error))
  assert.equal(b.parent_model_id, a.job_id)
  assert.deepEqual(b.parameters, { ...a.parameters, angle: 50 })
  assert.equal(sha(a.files.model), originalHash)
  for (const [key, model] of [['A', a], ['B', b]]) {
    const status = jobResult(await call('get_job_status', { job_id: model.job_id }))
    assert.deepEqual(status, model)
    assert.notEqual(model.write_pid, model.readback_pid)
    const verification = JSON.parse(readFileSync(model.files.verification, 'utf8'))
    assert.deepEqual(verification.adjacency, [[0, 1], [1, 2]])
    assert.equal(verification.measured.height_m, 12)
    assert.equal(verification.measured.platform_width_m, 4)
    assert.ok(Math.abs(verification.error.angle_deg) < 0.005)
    report[key] = { job_id: model.job_id, measured: verification.measured, files: model.files }
  }
  return { ...report, parent_sha256_unchanged: originalHash }
}

export function apply(ctx, config) {
  void check(ctx, config).then(
    result => writeFileSync(config.reportPath, JSON.stringify({ ok: true, ...result }, null, 2)),
    error => writeFileSync(config.reportPath, JSON.stringify({ ok: false, error: String(error) }, null, 2)),
  )
}
