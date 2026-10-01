const { app, BrowserWindow, dialog, ipcMain, shell } = require("electron");
const { spawn, execFile } = require("node:child_process");
const fs = require("node:fs");
const http = require("node:http");
const path = require("node:path");

const ROOT = path.resolve(__dirname, "..");
const PYTHON = path.join(ROOT, ".venv", "Scripts", "python.exe");
const PORT = 8765;
const URL = `http://127.0.0.1:${PORT}/`;

let backend = null;
let win = null;

function health() {
  return new Promise((resolve) => {
    const req = http.get(`${URL}api/health`, (res) => {
      res.resume();
      resolve(res.statusCode === 200);
    });
    req.on("error", () => resolve(false));
    req.setTimeout(1000, () => req.destroy());
  });
}

async function waitForBackend(timeoutMs) {
  const end = Date.now() + timeoutMs;
  while (Date.now() < end) {
    if (await health()) return true;
    if (backend && backend.exitCode !== null) return false;
    await new Promise((r) => setTimeout(r, 300));
  }
  return false;
}

function startBackend() {
  if (!fs.existsSync(PYTHON)) {
    throw new Error(`Python ortamı bulunamadı: ${PYTHON}\nÖnce kurulum.cmd dosyasını çalıştır.`);
  }
  if (!fs.existsSync(path.join(ROOT, "frontend", "out", "index.html"))) {
    throw new Error("Arayüz derlenmemiş (frontend/out yok).\nÖnce kurulum.cmd dosyasını çalıştır.");
  }
  const dataDir = path.join(ROOT, "data");
  fs.mkdirSync(dataDir, { recursive: true });
  const log = fs.openSync(path.join(dataDir, "backend.log"), "a");
  backend = spawn(PYTHON, ["-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", String(PORT)], {
    cwd: path.join(ROOT, "backend"),
    stdio: ["ignore", log, log],
    windowsHide: true,
  });
}

function stopBackend() {
  if (!backend || backend.exitCode !== null) return;
  execFile("taskkill", ["/pid", String(backend.pid), "/T", "/F"], { windowsHide: true });
  backend = null;
}

function createWindow() {
  win = new BrowserWindow({
    width: 1400,
    height: 900,
    minWidth: 1100,
    minHeight: 700,
    backgroundColor: "#020617",
    title: "Video Studio",
    autoHideMenuBar: true,
    webPreferences: {
      preload: path.join(__dirname, "preload.js"),
      contextIsolation: true,
      sandbox: true,
    },
  });

  // Uygulama dışına giden bağlantılar varsayılan tarayıcıda açılır.
  win.webContents.setWindowOpenHandler(({ url }) => {
    void shell.openExternal(url);
    return { action: "deny" };
  });
  win.webContents.on("will-navigate", (event, url) => {
    if (!url.startsWith(URL)) {
      event.preventDefault();
      void shell.openExternal(url);
    }
  });

  void win.loadFile(path.join(__dirname, "loading.html"));
}

ipcMain.handle("pick-folder", async () => {
  const result = await dialog.showOpenDialog(win, { properties: ["openDirectory", "createDirectory"] });
  return result.canceled ? null : result.filePaths[0];
});

ipcMain.handle("open-path", async (_event, target) => {
  const error = await shell.openPath(String(target));
  if (error) throw new Error(error);
});

if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on("second-instance", () => {
    if (!win) return;
    if (win.isMinimized()) win.restore();
    win.focus();
  });

  app.whenReady().then(async () => {
    createWindow();
    try {
      if (!(await health())) startBackend();
      if (!(await waitForBackend(30000))) {
        throw new Error("Arka uç 30 saniyede açılmadı. Ayrıntı: data/backend.log");
      }
      await win.loadURL(URL);
    } catch (e) {
      dialog.showErrorBox("Video Studio açılamadı", e instanceof Error ? e.message : String(e));
      app.quit();
    }
  });

  app.on("window-all-closed", () => app.quit());
  app.on("before-quit", stopBackend);
}
