import { test } from 'node:test'
import assert from 'node:assert/strict'
import { feedState, marketOpen, FEED_PROBE } from './feed-state'

test('market hours are 9:15 to 15:30 IST on weekdays', () => {
  assert.equal(marketOpen(new Date('2026-12-17T06:30:00Z')), true) // Thu 12:00 IST
  assert.equal(marketOpen(new Date('2026-12-17T03:40:00Z')), false) // 09:10 IST
  assert.equal(marketOpen(new Date('2026-12-17T10:05:00Z')), false) // 15:35 IST
  assert.equal(marketOpen(new Date('2026-12-19T06:30:00Z')), false) // Saturday
})

test('live, delayed, none, closed and offline', () => {
  const fresh = { running_feeds: ['fyers'], seconds_since_last_tick: { [FEED_PROBE]: 3 } }
  assert.deepEqual(feedState(fresh, true), { kind: 'live', broker: 'fyers' })
  assert.deepEqual(feedState({ running_feeds: ['fyers'], seconds_since_last_tick: { [FEED_PROBE]: 600 } }, true), { kind: 'delayed', broker: 'fyers' })
  assert.deepEqual(feedState({ running_feeds: [] }, true), { kind: 'none' })
  assert.deepEqual(feedState(fresh, false), { kind: 'closed', broker: 'fyers' })
  assert.deepEqual(feedState(null, true), { kind: 'offline' })
})
