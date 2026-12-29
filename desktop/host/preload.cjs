const { contextBridge, ipcRenderer } = require('electron')
contextBridge.exposeInMainWorld('madk', {
    status: () => ipcRenderer.invoke('monitor', 'status'),
    choose: () => ipcRenderer.invoke('monitor', 'choose'),
    refresh: () => ipcRenderer.invoke('monitor', 'refresh'),
    unlink: () => ipcRenderer.invoke('monitor', 'unlink'),
    exportReport: () => ipcRenderer.invoke('monitor', 'diagnose'),
    toggleGlass: () => ipcRenderer.invoke('monitor', 'glass'),
    quit: () => ipcRenderer.invoke('monitor', 'quit'),
    subscribe(handler) {
        const listener = (_, state) => handler(state)
        ipcRenderer.on('snapshot', listener)
        return () => ipcRenderer.removeListener('snapshot', listener)
    },
})
