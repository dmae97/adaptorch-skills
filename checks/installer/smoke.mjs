import assert from 'node:assert/strict'
import {execFileSync} from 'node:child_process'
import {mkdtempSync, readFileSync, readdirSync, rmSync, statSync} from 'node:fs'
import {tmpdir} from 'node:os'
import {resolve, join} from 'node:path'
import {parse} from 'yaml'

const root = resolve(import.meta.dirname, '../..')
const cli = resolve(import.meta.dirname, 'node_modules/skills/bin/cli.mjs')
const catalog = JSON.parse(readFileSync(join(root, 'catalog.json'), 'utf8'))
const names = catalog.skills.map(s => s.name).sort()
const contents = path => readFileSync(path, 'utf8')
for (const {name, description} of catalog.skills) {
  const dir = resolve(root, 'skills', name)
  const front = parse(contents(join(dir, 'SKILL.md')).split('---\n')[1])
  assert.deepEqual(front, {name, description, license: 'ClassicMate Installation and Use License. Copyright (c) 2026 ClassicMate. LICENSE.txt has complete terms'})
  const card = parse(contents(join(dir, 'agents/openai.yaml'))).interface
  assert.ok(card.display_name && card.short_description.length >= 25 &&
    card.short_description.length <= 64)
  assert.ok(card.default_prompt.startsWith('Use $' + name + ' '))
}

for (const [host, folder, wanted] of [
  ['codex', '.agents', names],
  ['cursor', '.agents', ['adaptorch-verify']],
  ['claude-code', '.claude', ['adaptorch-pr-guard']]
]) {
  const cwd = mkdtempSync(join(tmpdir(), 'adaptorch-smoke-'))
  try {
    const env = {...process.env, HOME: cwd, USERPROFILE: cwd, CI: 'true',
      SKILLS_NO_CONFIG: '1', DISABLE_TELEMETRY: '1', DO_NOT_TRACK: '1',
      XDG_CONFIG_HOME: join(cwd, '.config'), CODEX_HOME: join(cwd, '.codex')}
    execFileSync(process.execPath, [cli, 'add', root, '--agent', host,
      '--copy', '-y', '--skill', wanted.length === 1 ? wanted[0] : '*'],
      {cwd, env, timeout: 60000, stdio: 'pipe'})
    const base = join(cwd, folder, 'skills')
    assert.deepEqual(readdirSync(base).sort(), wanted)
    for (const name of wanted) {
      const dir = join(base, name)
      const script = name === 'adaptorch-verify' ? ['scripts/test_gate.py'] : []
      assert.deepEqual(readdirSync(dir).sort(), ['LICENSE.txt', 'SKILL.md', 'agents', ...(script.length ? ['scripts'] : [])])
      assert.deepEqual(readdirSync(join(dir, 'agents')), ['openai.yaml'])
      for (const path of ['LICENSE.txt', 'SKILL.md', 'agents/openai.yaml', ...script]) {
        assert.ok(statSync(join(dir, path)).isFile())
        assert.deepEqual(readFileSync(join(dir, path)), readFileSync(join(root, 'skills', name, path)))
      }
    }
    console.log(host, 'verified', wanted.length, 'installed skills and UI metadata')
  } finally {
    rmSync(cwd, {recursive: true, force: true})
  }
}
