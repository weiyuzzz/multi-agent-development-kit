// JSON.parse keeps only the last occurrence of each decoded key. In valid JSON
// every colon outside a string introduces exactly one object member.
function parseUniqueJson(text) {
    const value = JSON.parse(text)
    let members = 0
    let quoted = false
    for (let i = 0; i < text.length; i++) {
        if (quoted && text[i] === '\\') i++
        else if (text[i] === '"') quoted = !quoted
        else if (!quoted && text[i] === ':') members++
    }
    if (members !== countMembers(value)) throw Error('Duplicate JSON field')
    return value
}

function countMembers(value) {
    let count = 0
    const pending = [value]
    while (pending.length) {
        const item = pending.pop()
        if (item === null || typeof item !== 'object') continue
        const array = Array.isArray(item)
        const children = array ? item : Object.values(item)
        if (!array) count += children.length
        for (const child of children) pending.push(child)
    }
    return count
}

module.exports = { parseUniqueJson }
