export const meta = {
  name: 'batch',
  description: 'Implement independent Phased pieces with disjoint file ownership and report missing work.',
}

// Validate the entire batch before launching even the first agent.
if (!Array.isArray(args) || !args.length || args.length > 1000)
  throw new Error('Supply 1–1000 pieces with id, prompt and files.')
const ids = new Set()
const owned = []
for (const {id, prompt, files} of args) {
  if (typeof id !== 'string' || !id.trim() || id !== id.trim() || ids.has(id) ||
      typeof prompt !== 'string' || !prompt.trim() || !Array.isArray(files) || !files.length)
    throw new Error('Each piece needs a unique nonempty id, a full prompt and explicit files.')
  ids.add(id)
  for (const file of files) {
    if (typeof file !== 'string' || !file.trim() || /[\\:*?\x00-\x1f]/.test(file) ||
        file.split('/').some(part => !part || part === '.' || part === '..') ||
        /^(\.phased|phased\.json|phases|\.git)(\/|$)/i.test(file))
      throw new Error('Use concrete project-relative files outside Phased control files.')
    const key = file.normalize().toLowerCase()
    if (owned.some(path => path === key || key.startsWith(path + '/') || path.startsWith(key + '/')))
      throw new Error('Overlapping file ownership for ' + file)
    owned.push(key)
  }
}

const schema = {
  type: 'object', required: ['status', 'summary'], additionalProperties: false,
  properties: {status: {type: 'string', enum: ['done', 'missing']}, summary: {type: 'string'}},
}
const results = await parallel(args.map(({id, prompt, files}) => () => agent(
  prompt + '\nEdit only these files: ' + JSON.stringify(files) +
  '\nWork directly. Do not delegate, commit or modify .phased/, phases/ or phased.json.' +
  ' Write and run targeted tests. Report changes and test results briefly.' +
  ' Report missing for incomplete work, failing tests or unavailable verification.',
  {label: id, schema},
)))
return args.map(({id}, index) => {
  const result = results[index]
  const summary = typeof result?.summary === 'string' ? result.summary.trim() : ''
  return {id, status: result?.status === 'done' && summary ? 'done' : 'missing', summary}
})
