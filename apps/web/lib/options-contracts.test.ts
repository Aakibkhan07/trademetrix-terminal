/**
 * Node-run assertions for `groupExpiries` in `lib/options-contracts.ts`.
 *
 * Run by `npm run test:lib`.
 */
import assert from 'node:assert/strict'
import { test } from 'node:test'

import { groupExpiries } from './options-contracts.js'

test('monthly is the last expiry of the nearest month, not the farthest listed contract', () => {
  // NSE lists weeklies, monthlies and long-dated contracts, nearest first.
  const g = groupExpiries(['16DEC', '23DEC', '30DEC', '06JAN', '13JAN', '27JAN', '24JUN', '30DEC'])
  assert.equal(g.weekly, '16DEC')
  assert.equal(g.monthly, '30DEC')
})

test('when the nearest expiry is the month end, it is both weekly and monthly', () => {
  const g = groupExpiries(['30DEC', '06JAN', '27JAN'])
  assert.equal(g.weekly, '30DEC')
  assert.equal(g.monthly, '30DEC')
})

test('a single listed expiry is the monthly too, and an empty list gives none', () => {
  assert.equal(groupExpiries(['30DEC']).monthly, '30DEC')
  assert.deepEqual(groupExpiries([]), { weekly: null, monthly: null, all: [] })
})
