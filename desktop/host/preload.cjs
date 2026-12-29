const { contextBridge, ipcRenderer } = require('electron')
contextBridge.exposeInMainWorld('madk', {
    transfer: (action, ticket) => ipcRenderer.invoke('monitor', 'transfer', { action, ticket }),
    status: () => ipcRenderer.invoke('monitor', 'status'),
    hub: (action) => ipcRenderer.invoke('monitor', 'hub', action),
    display: (name, value) => ipcRenderer.invoke('monitor', 'display', { name, value }),
    task: (id, url) => ipcRenderer.invoke('monitor', 'task', { id, url }),
    visit: (id, url) => ipcRenderer.invoke('monitor', 'visit', { id, url }),
    choose: () => ipcRenderer.invoke('monitor', 'choose'),
    refresh: () => ipcRenderer.invoke('monitor', 'refresh'),
    unlink: () => ipcRenderer.invoke('monitor', 'unlink'),
    bind: (id, pool, at) => ipcRenderer.invoke('monitor', 'bind', { id, pool, at }),
    focus: (id) => ipcRenderer.invoke('monitor', 'focus', id),
    note: (id, note) => ipcRenderer.invoke('monitor', 'note', { id, note }),
    legacy: () => ipcRenderer.invoke('monitor', 'legacy'),
    exportReport: () => ipcRenderer.invoke('monitor', 'diagnose'),
    toggleGlass: () => ipcRenderer.invoke('monitor', 'glass'),
    quit: () => ipcRenderer.invoke('monitor', 'quit'),
    subscribe(handler) {
        const listener = (_, state) => handler(state)
        ipcRenderer.on('snapshot', listener)
        return () => ipcRenderer.removeListener('snapshot', listener)
    },
})
