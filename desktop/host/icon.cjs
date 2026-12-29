// The same pixel art is used for the tray and all sizes of the Windows icon.
function bitmap(size) {
    const pixels = Buffer.alloc(size * size * 4)
    for (let row = 0; row < size; row++)
        for (let col = 0; col < size; col++) {
            const x = ((col + 0.5) * 32) / size - 0.5
            const y = ((row + 0.5) * 32) / size - 0.5
            if (
                Math.hypot(
                    Math.max(0, Math.abs(x - 15.5) - 9),
                    Math.max(0, Math.abs(y - 15.5) - 9),
                ) > 6
            )
                continue
            const line =
                x >= 5.5 &&
                x <= 25.5 &&
                y >= 7.5 &&
                y <= 23.5 &&
                (x <= 9.5 || x >= 21.5 || Math.abs(y - 18 + Math.abs(x - 15.5) * 1.2) < 3)
            pixels.writeUInt32LE(line ? 0xff0b1a25 : 0xff77cbd2, (row * size + col) * 4)
        }
    return pixels
}
module.exports = bitmap

if (require.main === module) {
    const sizes = [16, 32, 48, 64, 128, 256]
    const header = Buffer.alloc(6 + 16 * sizes.length)
    header.writeUInt16LE(1, 2)
    header.writeUInt16LE(sizes.length, 4)
    let offset = header.length
    const images = sizes.map((size, index) => {
        const image = Buffer.alloc(40 + size * size * 4 + Math.ceil(size / 32) * 4 * size)
        image.writeUInt32LE(40)
        image.writeUInt32LE(size, 4)
        image.writeUInt32LE(size * 2, 8)
        image.writeUInt16LE(1, 12)
        image.writeUInt16LE(32, 14)
        const pixels = bitmap(size)
        const stride = size * 4
        for (let row = 0; row < size; row++)
            pixels.copy(image, 40 + row * stride, (size - row - 1) * stride, (size - row) * stride)
        const i = 6 + 16 * index
        header[i] = header[i + 1] = size % 256
        header.writeUInt16LE(1, i + 4)
        header.writeUInt16LE(32, i + 6)
        header.writeUInt32LE(image.length, i + 8)
        header.writeUInt32LE(offset, i + 12)
        offset += image.length
        return image
    })
    require('node:fs').writeFileSync('dist/madk.ico', Buffer.concat([header, ...images]))
}
