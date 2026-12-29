const { join } = require('node:path')
const Ajv = require('ajv/dist/2020')
const packaged = process.versions.electron && require('electron').app.isPackaged
const schema = (name) =>
    require(join(__dirname, packaged ? '..' : '../..', 'schemas', name + '.schema.json'))
const validator = new Ajv()
validator.addFormat(
    'date-time',
    (value) =>
        /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?(Z|[+-]\d\d:\d\d)$/.test(value) &&
        Number.isFinite(Date.parse(value)),
)
const validateArchive = validator.compile(schema('desktop-observations'))
function check(value) {
    if (
        !validateArchive(value) ||
        value.pools.some((p, i) => p.id !== i + 1) ||
        value.bindings.some(
            (b) => !value.pools[b.pool - 1] || (b.until != null && b.from > b.until),
        )
    )
        throw Error('Invalid observation archive')
}
module.exports = { check, validateLegacy: validator.compile(schema('quota-summary')) }
