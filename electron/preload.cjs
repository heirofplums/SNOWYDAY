const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('snowydayDesktop', {
  command: command => ipcRenderer.send('studio:command', command),
  onMessage: listener => ipcRenderer.on('studio:message', (_, message) => listener(message)),
});
