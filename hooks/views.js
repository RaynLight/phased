// Pure views over a controller snapshot. Keep project text out of labels and hotkeys.
const blue = '#80baff', mint = '#55d9b5', gold = '#ffbf69', coral = '#ff8689', muted = '#8996ad'
const styles = {
  pending: ['○', muted, 'Queued'], running: ['◆', blue, 'Building'],
  verifying: ['◈', blue, 'Checking'], repairing: ['↻', gold, 'Repairing'],
  passed: ['✓', mint, 'Passed'], failed: ['×', coral, 'Failed'],
  skipped: ['–', muted, 'Skipped'], unavailable: ['!', coral, 'Unavailable'],
  review: ['◇', gold, 'Review'], paused: ['Ⅱ', gold, 'Paused']
}

function clean(value) {
  return String(value ?? '').replace(/[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]/g, ' ').trim()
}

function list(value) {
  return Array.isArray(value) ? value : []
}

function validResults(value) {
  return list(value).filter(r => r && typeof r.name === 'string' && typeof r.status === 'string')
}

function style(item) {
  if (item.status === 'running' && item.attempts > 0) return styles.repairing
  return Object.hasOwn(styles, item.status) ? styles[item.status] : styles.pending
}

function checks(board, index) {
  const phase = board.state.phases[index]
  const results = validResults(phase.status === 'verifying' ? board.live : phase.results)
  if (results.length) return results
  const names = new Set(['baseline'])
  for (const p of board.state.phases.slice(0, index + 1)) {
    for (const name of list(p.checks)) names.add(name)
  }
  return [...names].map(name => ({ name, status: 'pending' }))
}

function activity(board) {
  const { state, phase } = board
  const [, color, label] = style(phase)
  const attempt = 'Attempt ' + ((phase.attempts || 0) + 1) + ' of ' + state.cap
  const failure = validResults(phase.results).find(r => r.status === 'failed')
  const running = validResults(board.live).find(r => r.status === 'running')
  let message = attempt
  if (phase.status === 'review') message = '/phased:approve ' + phase.id
  if (phase.status === 'passed') message = 'All phases complete'
  if (phase.status === 'paused' || phase.status === 'failed') message = 'See /phased:status'
  if (phase.status === 'pending') message = 'Waiting for dispatch'
  if (phase.status === 'running' && failure) message = failure.name + '  ·  ' + attempt
  if (phase.status === 'verifying' && running) message = running.name + '  ·  ' + attempt
  return { color, label, message }
}

function elements({ Box, Text }) {
  const text = (value, props = {}) => Text({ wrap: 'truncate-end', children: [String(value)], ...props })
  const tag = (label, color) => text(' ' + label + ' ', { backgroundColor: color, color: '#102036', bold: true })
  const row = (children, props = {}) => Box({ flexDirection: 'row', columnGap: 1, children, ...props })
  const fill = child => Box({ flexGrow: 1, flexShrink: 1, minWidth: 0, children: [child] })
  return { text, tag, row, fill }
}

function meter(ui, board, width) {
  const { text, row } = elements(ui)
  const phases = board.state.phases
  const done = phases.filter(p => p.status === 'passed').length
  const count = Math.max(1, Math.min(phases.length, Math.floor((width + 1) / 3)))
  const bars = []
  for (let i = 0; i < count; i++) {
    const begin = Math.floor(i * phases.length / count)
    const end = Math.floor((i + 1) * phases.length / count)
    const phase = phases.slice(begin, end).find(p => p.status !== 'passed') || phases[begin]
    const length = Math.max(1, Math.floor(width / count) - 1)
    bars.push(text((phase.status === 'pending' ? '─' : '━').repeat(length), { color: style(phase)[1] }))
  }
  return row([...bars, text(done + '/' + phases.length + ' passed', { dimColor: true })])
}

export function band(ui, props, board, open, hide) {
  const { text, tag, row, fill } = elements(ui)
  const { state, phase } = board
  const { label, color, message } = activity(board)
  const wide = props.bodyColumns >= 75
  const title = clean(phase.title)
  const header = [tag('PHASED', mint)]
  if (wide) header.push(meter(ui, board, Math.min(30, props.bodyColumns - 55)))
  const next = props.bodyColumns >= 100 && state.active && state.phases[state.current]
  const hint = next ? '  Next  →  ' + clean(next.title) : ''
  header.push(fill(wide ? text(hint, { dimColor: true })
    : text(state.current + '/' + state.phases.length + '  ' + title, { bold: true })))
  if (wide && board.workers) header.push(text(workerCount(board.workers), { color: blue }))
  if (wide && board.cost && props.bodyColumns >= 100) header.push(text('$' + board.cost.toFixed(2) + ' session', { dimColor: true }))
  header.push(ui.Button({ key: 'details', label: 'Details', onPress: open }))
  header.push(ui.Button({ key: 'hide', label: 'Hide', plain: true, dimColor: true, onPress: hide }))
  const detail = [tag(label, color)]
  if (wide) detail.push(fill(text('Phase ' + state.current + '  ·  ' + title, { bold: true })))
  const limit = wide ? Math.floor(props.bodyColumns * 0.52) : props.bodyColumns - 15
  detail.push(ui.Box({ width: Math.max(1, limit), justifyContent: wide ? 'flex-end' : 'flex-start',
    children: [text(clean(message), { color })] }))
  return ui.Box({ flexDirection: 'column', paddingX: 1, children: [row(header), row(detail)] })
}

function workerCount(count) {
  return count + (count === 1 ? ' worker' : ' workers')
}

function checkRows(ui, results, compact) {
  const { text, row, fill } = elements(ui)
  const rows = []
  for (const result of results) {
    const [icon, color, label] = style(result)
    let info = result.status === 'running' ? 'Running' : label
    if (result.status === 'failed' && Number.isInteger(result.exit_code)) info += ' · exit ' + result.exit_code
    if (!compact && Number.isFinite(result.elapsed_s) && result.elapsed_s > 0) info += '  ' + result.elapsed_s.toFixed(2) + 's'
    rows.push(row([text(icon, { color }), fill(text(clean(result.name))), text(info, { color })]))
  }
  return rows
}

// The overview keeps the active phase and check in view even in a long plan.
// Checks and Handoff can still page through the entire run.
function windowStart(length, focus, limit) {
  return Math.max(0, Math.min(length - limit, focus - Math.floor(limit / 2)))
}

export function pane(ui, props, board, { tab, selected, unavailable }, navigate, close) {
  const { text, row, tag, fill } = elements(ui)
  const dock = props.placement === 'dock'
  const body = []
  const section = title => body.push(text(title, { bold: true, color: blue }))
  const paragraph = value => body.push(text(clean(value), { wrap: 'wrap' }))
  const gap = () => { if (dock) body.push(text(' ')) }
  const button = (label, hotkey, action, dim = false) => ui.Button({
    key: label, label, hotkey, plain: true, dimColor: dim, onPress: action
  })
  const panel = () => ui.Box({ flexDirection: 'column', paddingX: 1, children: body })
  const dismiss = ui.Button({ key: 'close', plain: true, label: 'Close', dimColor: true, onPress: close })
  const context = !board ? '' : !board.owned ? 'Another session'
    : (tab === 'Run' ? 'Phase ' : 'Current phase ') + board.state.current + ' of ' + board.state.phases.length
  body.push(row([tag('PHASED', mint), fill(text(context, { dimColor: true })), dismiss]))
  if (!board) {
    gap()
    section(unavailable ? 'Saved run unavailable' : 'No saved run')
    paragraph(unavailable ? 'Inspect .phased/state.json with /phased:status before continuing.'
      : 'Draft phases with /phased:plan, then start with /phased:run.')
    return panel()
  }
  const { state, phase } = board
  const { phases } = state
  const current = state.current - 1
  const { label, color, message } = activity(board)
  gap()
  body.push(row(['Run', 'Checks', 'Handoff'].map((name, i) =>
    button(name, String(i + 1), () => navigate(name, null), name !== tab)), { columnGap: props.bodyColumns >= 36 ? 3 : 1 }))
  gap()
  if (tab === 'Run') {
    body.push(meter(ui, board, Math.min(38, props.bodyColumns - 15)))
    gap()
    const limit = dock ? 6 : 3
    const start = windowStart(phases.length, current, limit)
    for (let index = start; index < Math.min(phases.length, start + limit); index++) {
      const p = phases[index]
      const [icon, tone, status] = style(p)
      const active = index === current
      const name = (phases.length > limit ? (index + 1) + '  ' : '') + clean(p.title)
      body.push(row([text(icon, { color: tone }), fill(text(name, { bold: active })),
        text(status, { color: tone, bold: active })]))
    }
    gap()
    body.push(row([tag(label, color), fill(text(clean(message), { bold: true }))]))
    if (board.workers) body.push(text(workerCount(board.workers), { color: blue }))
    if (phase.status === 'review') for (const item of list(phase.manual)) paragraph(item)
    gap()
    const results = checks(board, current)
    const first = results.findIndex(r => r.status !== 'passed')
    const offset = windowStart(results.length, first === -1 ? results.length - 1 : first, 5)
    const heading = phase.status === 'running' && phase.attempts ? 'LAST ATTEMPT' : 'CHECKS'
    section(heading + (results.length > 5 ? '   ·   2 for all ' + results.length : ''))
    body.push(...checkRows(ui, results.slice(offset, offset + 5), true))
    if (board.cost) {
      gap()
      body.push(text('$' + board.cost.toFixed(2) + '  ·  Session estimate', { dimColor: true }))
    }
  } else {
    let index = selected ?? current
    if (index < 0 || index >= phases.length) index = current
    if (tab === 'Handoff' && selected === null && !phase.handoff?.summary && current > 0) index--
    const p = phases[index]
    section((index + 1) + ' / ' + phases.length + '   ' + clean(p.title))
    const nav = []
    if (index > 0) nav.push(button('Prev', 'p', () => navigate(tab, index - 1)))
    if (index + 1 < phases.length) nav.push(button('Next', 'n', () => navigate(tab, index + 1)))
    if (selected !== null) nav.push(button('Follow', 'f', () => navigate(tab, null)))
    if (nav.length) body.push(row(nav))
    gap()
    if (tab === 'Checks') {
      const results = checks(board, index)
      const passes = results.filter(r => r.status === 'passed').length
      const attempt = p.status === 'verifying' ? (p.attempts || 0) + 1 : p.attempts
      const caption = attempt ? 'Attempt ' + attempt : 'Planned'
      body.push(text(caption + '   ·   ' + passes + '/' + results.length + ' passed', { bold: true }))
      body.push(...checkRows(ui, results, false))
      const problem = results.find(r => r.status === 'failed' || r.status === 'unavailable')
      if (problem || (index === current && state.reason)) {
        gap()
        section('DIAGNOSTICS')
        if (index === current && state.reason) paragraph(clean(state.reason).slice(0, 180))
        if (problem?.log) paragraph(problem.log)
        else paragraph('See /phased:status for the full report.')
      }
      if (p.manual?.length) {
        gap()
        section('MANUAL REVIEW')
        for (const item of list(p.manual)) paragraph(item)
      }
    } else {
      const handoff = p.handoff || {}
      paragraph(handoff.summary || 'Waiting for the phase agent to record a handoff.')
      for (const key of ['files', 'decisions', 'risks', 'resolved']) {
        if (!list(handoff[key]).length) continue
        gap()
        section(key.toUpperCase())
        for (const value of handoff[key]) paragraph('· ' + value)
      }
      for (const piece of list(p.batch)) {
        if (piece) paragraph(piece.id + '  ·  ' + piece.status + '  ' + piece.summary)
      }
    }
  }
  return panel()
}
