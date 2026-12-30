const { clamp } = require('./glance.cjs')

function frameRoom(area) {
    return {
        ...area,
        width: Math.max(1, area.width - 2),
        height: Math.max(1, area.height - 2),
    }
}

function inside(rect, area) {
    return rect.x >= area.x && rect.y >= area.y &&
        rect.x + rect.width <= area.x + area.width &&
        rect.y + rect.height <= area.y + area.height
}

function positionPanel(panel, rect, area) {
    panel.setBounds(rect, false)
    // Keep exact docking when possible. Only correct a physical pixel rounding overrun.
    if (!inside(panel.getBounds(), area)) panel.setBounds(clamp(rect, frameRoom(area)), false)
}

function fitWorkbench(win, screen) {
    if (!win || win.isDestroyed() || win.isMinimized() || win.isMaximized() || win.isFullScreen())
        return

    const rect = win.getBounds()
    const area = screen.getDisplayMatching(rect).workArea
    if (area.width <= 0 || area.height <= 0) return

    // A native frame can round outwards when converting DIPs to physical pixels.
    const room = frameRoom(area)
    const width = Math.min(640, room.width)
    const height = Math.min(560, room.height)
    const [oldWidth, oldHeight] = win.getMinimumSize()
    if (width !== oldWidth || height !== oldHeight) win.setMinimumSize(width, height)
    if (rect.width >= width && rect.height >= height && inside(rect, area)) return
    win.setBounds(clamp({
        ...rect,
        width: Math.max(width, rect.width),
        height: Math.max(height, rect.height),
    }, room))
}

module.exports = { fitWorkbench, positionPanel }
