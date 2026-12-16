import { test } from 'node:test'
import assert from 'node:assert/strict'
import { friendlyStatusMessage } from './http-status'

test('a gateway error while the API wakes up reads as starting up', () => {
  for (const s of [502, 503, 504]) {
    assert.match(friendlyStatusMessage(s), /starting up/)
  }
})

test('other errors never carry the raw page', () => {
  assert.equal(friendlyStatusMessage(500), 'Something went wrong on the server. Please try again.')
  assert.equal(friendlyStatusMessage(404), 'Request failed: 404')
})
