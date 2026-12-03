// What the page may ask of the app: open a page in the system browser (where the reader is already signed in to
// OpenRouter, ChatGPT and the rest), save a file where the reader chooses, know that it runs inside the app and which
// version it is, follow the app's updates (main.js), which the page shows, and fill the screen.
const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('desktop', {
  chooseLibraryFolder: () => ipcRenderer.invoke('storage:choose-folder'),
  openExternal: (url) => ipcRenderer.invoke('open-external', String(url)),
  saveFile: (name, data) => ipcRenderer.invoke('save-file', String(name),   // (a picture: its bytes, from the page's own world)
    Object.prototype.toString.call(data) === '[object ArrayBuffer]' ? data : String(data)),
  version: () => ipcRenderer.invoke('app:version'),
  updateState: () => ipcRenderer.invoke('update:state'),
  checkForUpdates: () => ipcRenderer.invoke('update:check'),
  downloadUpdate: () => ipcRenderer.invoke('update:download'),
  installUpdate: () => ipcRenderer.invoke('update:install'),
  dismissUpdate: () => ipcRenderer.invoke('update:dismiss'),
  onUpdate: (cb) => { ipcRenderer.on('update', (_e, s) => cb(s)); },
  fullScreen: (on) => ipcRenderer.invoke('window:fullscreen', on),
  // a YouTube video's transcript, read in a window of the app's own (main.js video:read); YouTube shown, to accept or sign in
  readVideo: (url) => ipcRenderer.invoke('video:read', String(url)),
  videoSignIn: () => ipcRenderer.invoke('video:signin'),
  // a part of the window as a JPEG (a video's frame: textfold/web/video.js), its bytes
  captureRect: (rect) => ipcRenderer.invoke('capture-rect', { x: rect.x, y: rect.y, width: rect.width, height: rect.height }),
  onFullScreen: (cb) => { ipcRenderer.on('fullscreen', (_e, on) => cb(on)); },
});
