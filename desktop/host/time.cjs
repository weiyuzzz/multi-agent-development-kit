// The Worker writes UTC timestamps with microseconds. Date.parse truncates them.
// Use the first whole millisecond at or after the boundary for the desktop clock.
function fraction(text) {
    return text.split('.')[1]?.split(/[Z+-]/)[0] ?? ''
}
// Compare before rounding so a generation timestamp just before the
// observation cannot make the file valid, even within one millisecond.
function outOfOrder(observed, generated) {
    const difference = Date.parse(observed) - Date.parse(generated)
    if (difference !== 0) return difference > 0
    const a = fraction(observed)
    const b = fraction(generated)
    return a.padEnd(b.length, '0') > b.padEnd(a.length, '0')
}
function boundaryTime(text) {
    if (text === null) return null
    if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:\d{2})$/.test(text))
        return NaN
    const [year, month, day] = text.slice(0, 10).split('-').map(Number)
    const date = new Date(0)
    date.setUTCFullYear(year, month - 1, day)
    if (date.getUTCDate() !== day || Number(text.slice(11, 13)) >= 24) return NaN
    return Date.parse(text) + (/[1-9]/.test(fraction(text).slice(3)) ? 1 : 0)
}
module.exports = { boundaryTime, outOfOrder }
