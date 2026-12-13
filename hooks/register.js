// Native read-only UI. Only the controller owns state and verification decisions.
import { band, pane } from './views.js'

const id = 'phased-run'
let board, stamp, signature, owner, directory
let opened = false, hidden = false, busy = false, unavailable = false, cost = 0
let tab = 'Run', selected = null, idle = 0, linger = 0, wake = 0

async function optional($, path) {
  try {
    return JSON.parse(await $.fs.read(path))
  } catch {
    return null
  }
}

async function readBoard($, root, session, force) {
  const dir = root + '/.phased'
  const file = dir + '/state.json'
  if (!(await $.fs.exists(file))) return null
  const info = await $.fs.stat(file)
  if (info.isLink || info.size > 4 * 1024 * 1024) throw new Error('Unsupported state file')
  const key = [file, info.mtimeMs, info.size].join(':')
  const state = !force && key === stamp && board ? board.state : await optional($, file)
  if (state?.schema !== 2 || !Array.isArray(state.phases) || !Number.isInteger(state.current)) {
    throw new Error('Unsupported saved run')
  }
  const phase = state.phases[state.current - 1]
  if (!phase || !state.phases.every(p => p && typeof p.title === 'string' && typeof p.id === 'string')) {
    throw new Error('Invalid phase list')
  }
  // A pause during preflight leaves the first undispatched phase pending on disk.
  if (!state.active && phase.status === 'pending') phase.status = 'paused'
  stamp = key
  const owned = session === state.session_id
  const dispatch = phase.dispatch_id
  let workers = 0, live = null
  if ((owned || opened || force) && state.active && /^[a-f0-9]{32}$/.test(dispatch)) {
    const folder = dir + '/workers/' + dispatch
    try {
      if (await $.fs.exists(folder)) {
        workers = (await $.fs.list(folder)).filter(f => !f.isLink && /^[a-f0-9]{64}\.json$/.test(f.name)).length
      }
    } catch { /* A worker can finish between reads. */ }
    if (phase.status === 'verifying' && [state.run_id, phase.verification_id].every(x => /^[a-f0-9]{32}$/.test(x))) {
      const path = [dir, 'runs', state.run_id, dispatch, phase.verification_id, 'progress.json'].join('/')
      const progress = await optional($, path)
      if (Array.isArray(progress?.results)) live = progress.results
    }
  }
  return { state, phase, owned, workers, live, cost: owned ? cost : 0 }
}

// Sample small local files outside render. Never block a redraw on I/O.
async function refresh($, force = false) {
  if (busy) return
  busy = true
  try {
    const root = await $.session.root()
    const session = await $.session.id()
    if (root !== directory || session !== owner) {
      directory = root
      owner = session
      board = stamp = null
      selected = null
      hidden = false
      cost = 0
    }
    const data = await readBoard($, root, session, force)
    unavailable = false
    const fresh = data?.state.run_id !== board?.state.run_id || (data?.state.active && !board?.state.active)
    if (fresh) selected = null
    if (fresh || data?.phase.dispatch_id !== board?.phase.dispatch_id) hidden = false
    if (data?.phase.status === 'passed' && board?.phase.status !== 'passed') linger = 20
    board = data
    const next = data ? JSON.stringify([stamp, data.owned, data.workers, data.live, data.cost]) : ''
    if (next !== signature || force) {
      signature = next
      $.ui.invalidate('ui.render')
    }
  } catch {
    // On read errors remove stale successes. The text status command remains available.
    if (!unavailable) {
      unavailable = true
      board = stamp = signature = null
      $.ui.invalidate('ui.render')
    }
  } finally {
    busy = false
  }
}

async function show($) {
  await refresh($, true)
  tab = 'Run'
  selected = null
  await $.ui.open({ id, title: 'Phased', focus: true, closeOnEscape: true, columns: 45, rows: 15 })
  opened = true
  $.ui.invalidate('ui.render')
}

function restoreStrip($) {
  opened = false
  $.ui.invalidate('ui.render')
}

export function register(on) {
  on('session.start', async ($, e, next) => {
    if (!e.isInteractive || !e.surface) return next(e)
    await refresh($)
    $.clock.every(600, async () => {
      if (linger && --linger === 0) $.ui.invalidate('ui.render')
      // Dormant projects need no continuous reads. An invocation wakes the panel immediately.
      if (wake) wake--
      else if (!opened && !(board?.owned && (board.state.active || board.phase.status === 'review')) && ++idle % 8) return
      await refresh($)
    })
    await $.command.register({ name: 'phases', description: 'Open the live Phased board and inspect verification results', immediate: true })
    return next(e)
  })
  on('skill.prompt', { skill: /^phased:(run|approve)$/ }, ($, e, next) => {
    wake = 30
    hidden = false
    return next(e)
  })
  on('session.measure', ($, e, next) => {
    if (typeof e.cost?.usd === 'number') cost = Math.round(e.cost.usd * 100) / 100
    return next(e)
  })
  on('command.run', { command: 'phases' }, async $ => {
    await show($)
    return {}
  })
  on('ui.close', { id }, ($, e, next) => {
    restoreStrip($)
    return next(e)
  }).catch(($, e, next) => next(e))
  on('ui.render', { component: 'AbovePrompt' }, async ($, e, next) => {
    if (opened || hidden || !board?.owned || e.props.hasSurvey || e.props.view?.agentId ||
        (board.phase.status === 'passed' && !linger)) return next(e)
    const ui = $.ui.resolve(e)
    const strip = band(ui, e.props, board, () => show($), () => {
      hidden = true
      $.ui.invalidate('ui.render')
    })
    // Prior to 2.1.323 the band is shared with other mods.
    return ui.Box({ flexDirection: 'column', children: [strip, await next(e)] })
  })
  on('ui.render', { component: 'Pane' }, ($, e, next) => {
    if (e.requestId !== id) return next(e)
    return pane($.ui.resolve(e), e.props, board, { tab, selected, unavailable }, (name, index) => {
      tab = name
      selected = index
      $.ui.invalidate('ui.render')
    }, async () => {
      await $.ui.close({ id })
      restoreStrip($)
    })
  })
}
