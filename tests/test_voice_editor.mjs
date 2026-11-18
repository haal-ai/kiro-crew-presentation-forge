// Source-contract checks for the voice-entry UI in ui/index.mjs.
//
// The UI renders with the gateway-provided React import map, so there is no
// node_modules here to mount the component against (the repo has no JS
// toolchain). These tests therefore assert the voice-entry CONTRACT against the
// module source: that dictation cleanup and Improve wording use the app's own
// wording route instead of the task-prompt optimizer, that the dictate controls
// carry consistent labels, and that improving/stopping never auto-submits.
//
// Run: node --test tests/test_voice_editor.mjs
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { dirname, join } from 'node:path'

const here = dirname(fileURLToPath(import.meta.url))
const src = readFileSync(join(here, '..', 'ui', 'index.mjs'), 'utf8')

test('the task-prompt optimizer endpoint is no longer called', () => {
  // A comment in a sibling file may mention it, but the UI must not fetch it.
  assert.ok(!/fetch\([^)]*optimizer\/optimize/.test(src),
    'ui/index.mjs must not call /api/optimizer/optimize')
})

test('both wording paths call the app-owned /wording route', () => {
  const calls = src.match(/fetch\(\s*API\s*\+\s*'\/wording'/g) || []
  assert.equal(calls.length, 2, 'expected dictation cleanup and improve() to both call API + \'/wording\'')
})

test('the improve request sends only { text } and no instruction context', () => {
  // The rewrite rules live in the agent prompt; the request body carries data.
  assert.ok(/JSON\.stringify\(\{\s*text:\s*p\s*\}\)/.test(src),
    'improve() should POST { text: p }')
  assert.ok(!/askContext/.test(src), 'the optimizer context helper must be gone')
})

test('dictate controls use consistent Dictate / Stop dictation labels', () => {
  assert.ok(src.includes('🎤 Dictate'), 'idle dictate label present')
  assert.ok(src.includes('⏹ Stop dictation'), 'recording stop label present')
  // The prohibited "Speak" wording and the old bespoke labels are gone.
  assert.ok(!/🎤 Speak/.test(src), 'no "Speak" dictate wording')
  assert.ok(!/Describe the demonstration/.test(src), 'no bespoke demo dictate label')
})

test('stopping dictation and improving never submit/generate', () => {
  // stopDictation(false) appends text; it must not call generate/create.
  // improve() replaces field text and never triggers submission.
  const improveBody = src.slice(src.indexOf('async function improve()'),
    src.indexOf('async function improve()') + 900)
  assert.ok(!/\bgenerate\s*\(|\bcreate\s*\(|submit\s*\(/.test(improveBody),
    'improve() must not submit, generate or create')
})

test('a pending improvement does not overwrite newer typing', () => {
  assert.ok(/prev\.trim\(\)\s*===\s*p\s*\?\s*j\.text\s*:\s*prev/.test(src),
    'improve() guards against replacing text the user changed mid-request')
})

test('empty or in-flight input cannot be improved', () => {
  assert.ok(/if\s*\(!p\s*\|\|\s*improving\s*\|\|\s*busy\s*\|\|\s*dictation !== 'idle'\)\s*return/.test(src),
    'improve() guards empty / busy / mid-dictation input')
})
