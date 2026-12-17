import { test } from 'node:test'
import assert from 'node:assert/strict'
import { symbolName } from './symbol-name'

test('weekly Sensex option', () => {
  assert.deepEqual(symbolName('BSE:SENSEX26D1783600CE'), { name: 'SENSEX 83600 CE', detail: '17 Dec' })
})

test('weekly Nifty option with a single-digit month', () => {
  assert.deepEqual(symbolName('NSE:NIFTY2610625600PE'), { name: 'NIFTY 25600 PE', detail: '6 Jan' })
})

test('monthly option', () => {
  assert.deepEqual(symbolName('NSE:NIFTY26DEC25600PE'), { name: 'NIFTY 25600 PE', detail: 'Dec' })
})

test('future', () => {
  assert.deepEqual(symbolName('NSE:BANKNIFTY26DECFUT'), { name: 'BANKNIFTY FUT', detail: 'Dec' })
})

test('equity and index lose their suffix', () => {
  assert.deepEqual(symbolName('NSE:RELIANCE-EQ'), { name: 'RELIANCE', detail: '' })
  assert.deepEqual(symbolName('BSE:SENSEX-INDEX'), { name: 'SENSEX', detail: '' })
})

test('empty input', () => {
  assert.deepEqual(symbolName(undefined), { name: '', detail: '' })
})
