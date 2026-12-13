import type { On } from 'claude-code'
import { expect, mock, test } from 'claude-code/testing'

const session = { cwd: '/project', surface: 'terminal', isInteractive: true } as const
const viewport = { columns: 108, rows: 32, isFullscreen: true }
const command = { command: 'phases', args: '', origin: { kind: 'composer' }, presentation: viewport } as const
const band = {
  plugin: 'phased', component: 'AbovePrompt', surface: 'terminal', viewport,
  props: { hasSurvey: false, isCollapsed: false, isWorking: true, maxRows: 8, bodyColumns: 108,
    scroll: { offset: 0, bodyRows: 7 }, view: {} },
} as const
const pane = {
  plugin: 'phased', component: 'Pane', surface: 'terminal', viewport, requestId: 'phased-run',
  props: { title: 'Phased', isFocused: true, bodyColumns: 45, placement: 'dock',
    scroll: { offset: 0, bodyRows: 24 }, view: {} },
} as const

function run() {
  const previous = {
    n: 1, id: 'schema', title: 'Define schema', status: 'passed', attempts: 1,
    checks: [], results: [{ name: 'baseline', status: 'passed', elapsed_s: 0.42 }],
    handoff: { summary: 'Created schema', files: ['schema.sql'] },
  }
  const current = {
    n: 2, id: 'api', title: 'Serve catalog', status: 'running', attempts: 0,
    checks: ['catalog'], dispatch_id: 'b'.repeat(32), verification_id: 'c'.repeat(32),
  }
  return { schema: 2, run_id: 'a'.repeat(32), session_id: 'owner', active: true, cap: 3,
    phases: [previous, current] as const, current: 2, total: 2 }
}

// Stub only the host boundary. The plugin reads the same paths as in a real session.
function project(on: On, state?: ReturnType<typeof run>) {
  const clock = mock.clock(on)
  const commands: string[] = [], opened: string[] = [], closed: string[] = []
  const files = new Map<string, string>()
  const dir = session.cwd + '/.phased'
  const path = dir + '/state.json'
  if (state) files.set(path, JSON.stringify(state))
  on('session.start', () => ({ cwd: session.cwd }))
  on('session.root', () => ({ value: session.cwd }))
  on('session.id', () => ({ value: 'owner' }))
  on('command.register', (_, e) => {
    commands.push(e.name)
    return { value: { command: e.name } }
  })
  on('ui.open', (_, e) => { opened.push(e.id); return { value: { isPlaced: true } } })
  on('ui.close', (_, e) => { closed.push(e.id); return { value: undefined } })
  on('fs.exists', (_, e) => ({ value: files.has(e.path) }))
  on('fs.stat', (_, e) => ({ value: { kind: 'file', size: files.get(e.path)?.length ?? 0,
    mtimeMs: 1, isLink: false } }))
  on('fs.read', (_, e) => files.has(e.path) ? { value: files.get(e.path)! } : { deny: 'Missing file' })
  return { clock, commands, opened, closed, files, dir, path }
}

test('an empty project leaves the prompt untouched and /phases offers a way to start', async ($, on) => {
  const { commands, opened, closed } = project(on)
  await $.session.start(session)
  expect(commands).toContain('phases')
  const strip = await $.ui.mount(band)
  expect(await strip.keepsBeneath()).toBe(true)
  expect(await strip.find({ key: 'details' })).toBeUndefined()
  await $.command.run(command)
  expect(opened).toEqual([pane.requestId])
  const panel = await $.ui.mount(pane)
  expect(await panel.find({ type: 'Text', text: /\/phased:run/ })).toBeDefined()
  await panel.press({ key: 'close' })
  expect(closed).toEqual([pane.requestId])
})

test('another session’s run is visible on request but never takes over the prompt', async ($, on) => {
  const state = run()
  state.session_id = 'other'
  project(on, state)
  await $.session.start(session)
  const strip = await $.ui.mount(band)
  expect(await strip.find({ key: 'details' })).toBeUndefined()
  await $.command.run(command)
  const panel = await $.ui.mount(pane)
  expect(await panel.find({ type: 'Text', text: /Serve catalog/ })).toBeDefined()
})

test('the owner can hide the strip until the next dispatch', async ($, on) => {
  const state = run()
  const { clock, files, path } = project(on, state)
  await $.session.start(session)
  const strip = await $.ui.mount(band)
  expect(await strip.keepsBeneath()).toBe(true)
  expect(await strip.find({ type: 'Text', text: /Serve catalog/ })).toBeDefined()
  await strip.press({ key: 'hide' })
  await clock.advance(1000)
  expect(await strip.find({ key: 'details' })).toBeUndefined()
  state.phases[1].dispatch_id = 'd'.repeat(32)
  state.phases[1].title = 'Ship catalog'
  files.set(path, JSON.stringify(state))
  await clock.advance(1000)
  expect(await strip.find({ type: 'Text', text: /Ship catalog/ })).toBeDefined()
})

test('the strip yields to surveys and agent views', async ($, on) => {
  project(on, run())
  await $.session.start(session)
  for (const extra of [{ hasSurvey: true }, { view: { agentId: 'worker' } }]) {
    const strip = await $.ui.mount({ ...band, props: { ...band.props, ...extra } })
    expect(await strip.keepsBeneath()).toBe(true)
    expect(await strip.find({ key: 'details' })).toBeUndefined()
    await strip.unmount()
  }
})

test('the strip follows worker arrivals and departures without a state rewrite', async ($, on) => {
  const state = run()
  const { clock, files, dir } = project(on, state)
  const folder = dir + '/workers/' + state.phases[1].dispatch_id
  files.set(folder, '')
  const worker = { name: 'd'.repeat(64) + '.json', kind: 'file', size: 10, mtimeMs: 1, isLink: false } as const
  const workers = [worker]
  on('fs.list', (_, e) => ({ value: e.path === folder ? workers : [] }))
  await $.session.start(session)
  const strip = await $.ui.mount(band)
  expect(await strip.find({ type: 'Text', text: /1 worker/ })).toBeDefined()
  workers.pop()
  await clock.advance(1000)
  expect(await strip.find({ type: 'Text', text: /1 worker/ })).toBeUndefined()
})

test('Details opens the run and the tabs navigate checks and the last handoff', async ($, on) => {
  const { opened } = project(on, run())
  await $.session.start(session)
  const strip = await $.ui.mount(band)
  await strip.press({ key: 'details' })
  expect(opened).toEqual([pane.requestId])
  expect(await strip.find({ key: 'details' })).toBeUndefined()
  const panel = await $.ui.mount(pane)
  await panel.press({ key: 'Checks' })
  expect(await panel.find({ type: 'Text', text: /^catalog$/ })).toBeDefined()
  await panel.press({ key: 'Prev' })
  expect(await panel.find({ type: 'Text', text: /Define schema/ })).toBeDefined()
  await panel.press({ key: 'Follow' })
  expect(await panel.find({ type: 'Text', text: /Serve catalog/ })).toBeDefined()
  await panel.press({ key: 'Handoff' })
  expect(await panel.find({ type: 'Text', text: /schema\.sql/ })).toBeDefined()
  await panel.press({ key: 'Run' })
  expect(await panel.find({ type: 'Text', text: /schema\.sql/ })).toBeUndefined()
})

test('closing the pane restores the strip for the active run', async ($, on) => {
  const { closed } = project(on, run())
  await $.session.start(session)
  const strip = await $.ui.mount(band)
  await $.command.run(command)
  expect(await strip.find({ key: 'details' })).toBeUndefined()
  const panel = await $.ui.mount(pane)
  await panel.press({ key: 'close' })
  expect(closed).toEqual([pane.requestId])
  expect(await strip.find({ key: 'details' })).toBeDefined()
})

test('an inactive pending phase displays as paused before dispatch', async ($, on) => {
  const state = run()
  state.active = false
  state.phases[1].status = 'pending'
  project(on, state)
  await $.session.start(session)
  const strip = await $.ui.mount(band)
  expect(await strip.find({ type: 'Text', text: /paused/i })).toBeDefined()
})

test('the strip tracks live checks without a state rewrite and clears when the run disappears', async ($, on) => {
  const state = run()
  const phase = state.phases[1]
  phase.status = 'verifying'
  const { clock, files, dir, path } = project(on, state)
  const progress = [dir, 'runs', state.run_id, phase.dispatch_id, phase.verification_id, 'progress.json'].join('/')
  files.set(progress, JSON.stringify({ results: [{ name: 'baseline', status: 'running' }] }))
  await $.session.start(session)
  const strip = await $.ui.mount(band)
  expect(await strip.find({ type: 'Text', text: /baseline/ })).toBeDefined()
  files.set(progress, JSON.stringify({ results: [
    { name: 'baseline', status: 'passed' }, { name: 'catalog', status: 'running' },
  ] }))
  await clock.advance(1000)
  expect(await strip.find({ type: 'Text', text: /baseline/ })).toBeUndefined()
  expect(await strip.find({ type: 'Text', text: /^catalog/ })).toBeDefined()
  files.delete(path)
  await clock.advance(1000)
  expect(await strip.find({ key: 'details' })).toBeUndefined()
})

test('unreadable state clears old results and never suggests starting over', async ($, on) => {
  const { files, path, clock } = project(on, run())
  await $.session.start(session)
  await $.command.run(command)
  const panel = await $.ui.mount(pane)
  files.set(path, '{')
  await clock.advance(1000)
  expect(await panel.find({ type: 'Text', text: /Serve catalog/ })).toBeUndefined()
  expect(await panel.find({ type: 'Text', text: /phased:status/ })).toBeDefined()
  files.set(path, JSON.stringify(run()))
  await clock.advance(1000)
  expect(await panel.find({ type: 'Text', text: /Serve catalog/ })).toBeDefined()
})

test('the latest failure is actionable until the retry starts verification', async ($, on) => {
  const state = run()
  const { files, path, clock } = project(on)
  const current = { ...state.phases[1], attempts: 1,
    results: [{ name: 'catalog', status: 'failed', exit_code: 2, log: '.phased/runs/check.log' }] }
  const save = () => files.set(path, JSON.stringify({ ...state, phases: [state.phases[0], current] }))
  save()
  await $.session.start(session)
  const strip = await $.ui.mount(band)
  expect(await strip.find({ type: 'Text', text: /Repairing/ })).toBeDefined()
  expect(await strip.find({ type: 'Text', text: /Attempt 2 of 3/ })).toBeDefined()
  await strip.press({ key: 'details' })
  const panel = await $.ui.mount(pane)
  await panel.press({ key: 'Checks' })
  expect(await panel.find({ type: 'Text', text: /exit 2/ })).toBeDefined()
  expect(await panel.find({ type: 'Text', text: /check\.log/ })).toBeDefined()
  current.status = 'verifying'
  save()
  await clock.advance(1000)
  expect(await panel.find({ type: 'Text', text: /exit 2/ })).toBeUndefined()
  expect(await panel.find({ type: 'Text', text: /Attempt 2/ })).toBeDefined()
})

test('review shows the command until the controller records approval, then the strip expires', async ($, on) => {
  const state = run()
  state.active = false
  state.phases[1].status = 'review'
  const { files, path, clock } = project(on, state)
  await $.session.start(session)
  const strip = await $.ui.mount({ ...band, props: { ...band.props, bodyColumns: 56 } })
  expect(await strip.find({ type: 'Text', text: /phased:approve api/ })).toBeDefined()
  state.phases[1].status = 'passed'
  files.set(path, JSON.stringify({ ...state, snapshot: 'verified' }))
  await clock.advance(1000)
  expect(await strip.find({ type: 'Text', text: /All phases complete/ })).toBeDefined()
  await clock.advance(13000)
  expect(await strip.find({ key: 'details' })).toBeUndefined()
})
