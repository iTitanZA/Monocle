const { BrowserWindow, session } = require("electron");

function openOAuthWindow(options) {
  const { url, redirectRegex, title = "Sign in" } = options;

  return new Promise((resolve, reject) => {
    const win = new BrowserWindow({
      width: 500,
      height: 700,
      webPreferences: {
        nodeIntegration: false,
        contextIsolation: true,
      },
    });

    const ses = win.webContents.session;

    const cleanup = () => {
      try { ses.webRequest.onBeforeRedirect({ urls: ["*://*/*"] }, () => {}); } catch (_) {}
      try { ses.webRequest.onCompleted({ urls: ["*://*/*"] }, () => {}); } catch (_) {}
      win.close();
    };

    ses.webRequest.onBeforeRedirect({ urls: ["*://*/*"] }, (details) => {
      const target = details.redirectURL || "";
      if (redirectRegex && redirectRegex.test(target)) {
        cleanup();
        try {
          const u = new URL(target);
          const code = u.searchParams.get("code") || u.searchParams.get("exchange_code") || u.searchParams.get("authorization_code");
          const state = u.searchParams.get("state");
          resolve({ code, state, url: target });
        } catch (e) {
          reject(e);
        }
      }
    });

    win.on("closed", () => {
      cleanup();
      reject(new Error("Window closed"));
    });

    win.loadURL(url);
    win.setTitle(title);
  });
}

module.exports = { openOAuthWindow };
