const { test } = require('node:test')
const assert = require('node:assert/strict')
const { inside, place } = require('./secondary-layout.cjs')

test('secondary display keeps the complete window inside its work area after scaling', () => {
    const left = { x: -1536, y: 0, width: 1536, height: 824 }
    const scaled = { x: -1358, y: 32, width: 1477, height: 951 }
    assert.equal(inside(scaled, left), false)
    assert.deepEqual(place(scaled, left), { x: -1358, y: 32, width: 1180, height: 760 })
    for (const area of [left, { ...left, x: 1920, y: -120 }, { ...left, x: 0, y: -864, width: 1100 }]) {
        assert.ok(inside(place(scaled, area), area))
        assert.ok(inside({ x: area.x, y: area.y, width: 64, height: 160 }, area))
        assert.ok(!inside({ x: area.x, y: area.y - 1, width: 64, height: 160 }, area))
    }
})
