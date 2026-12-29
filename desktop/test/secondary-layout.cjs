function inside(rect, area) {
    return rect.x >= area.x && rect.y >= area.y &&
        rect.x + rect.width <= area.x + area.width &&
        rect.y + rect.height <= area.y + area.height
}

function place(rect, area) {
    const width = Math.min(rect.width, area.width - 16, 1180)
    const height = Math.min(rect.height, area.height - 16, 760)
    return {
        x: area.x + Math.round((area.width - width) / 2),
        y: area.y + Math.round((area.height - height) / 2),
        width,
        height,
    }
}

module.exports = { inside, place }
