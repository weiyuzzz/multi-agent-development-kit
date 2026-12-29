import { defineConfig } from 'vite'

// Vite derives this list from the modules in the emitted renderer chunks.
export default defineConfig({
    build: { license: { fileName: 'renderer-licenses.json' } },
})
