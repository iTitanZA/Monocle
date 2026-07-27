const express = require("express");
const SteamAuth = require("node-steam-openid");

const AUTH_PORT = 38475;
const STEAM_API_KEY = process.env.STEAM_API_KEY || "";

function createAuthServer(onCallback) {
  const app = express();

  const steam = new SteamAuth({
    realm: `http://127.0.0.1:${AUTH_PORT}`,
    returnUrl: `http://127.0.0.1:${AUTH_PORT}/auth/steam/callback`,
    apiKey: STEAM_API_KEY,
  });

  app.get("/auth/steam", async (req, res) => {
    try {
      const redirectUrl = await steam.getRedirectUrl();
      res.redirect(redirectUrl);
    } catch (err) {
      res.status(500).send("Steam auth error: " + (err.message || "unknown"));
    }
  });

  app.get("/auth/steam/callback", async (req, res) => {
    try {
      const user = await steam.authenticate(req);
      if (user && user.steamid) {
        onCallback(null, {
          platform_id: "steam",
          user_id: user.steamid,
          username: user.username || user.steamid,
        });
        res.send("<html><body><h1>Steam linked successfully!</h1><p>You can close this window.</p></body></html>");
      } else {
        onCallback(new Error("No user from Steam"));
        res.status(400).send("Authentication failed");
      }
    } catch (err) {
      onCallback(err);
      res.status(400).send("Authentication failed: " + (err.message || "unknown"));
    }
  });

  // Epic Callback
  app.get("/auth/epic/callback", async (req, res) => {
    const code = req.query.code;
    if (code) {
      onCallback(null, {
        platform_id: "epic",
        user_id: "epic_" + code.slice(0, 20),
        username: "Epic User",
        credentials: code,
      });
      res.send("<html><body><h1>Epic Games linked successfully!</h1><p>You can close this window.</p></body></html>");
    } else {
      onCallback(new Error("No code from Epic"));
      res.status(400).send("Epic authentication failed: No code");
    }
  });

  // GOG Callback
  app.get("/auth/gog/callback", async (req, res) => {
    const code = req.query.code;
    if (code) {
      onCallback(null, {
        platform_id: "gog",
        user_id: "gog_" + code.slice(0, 20),
        username: "GOG User",
        credentials: code,
      });
      res.send("<html><body><h1>GOG linked successfully!</h1><p>You can close this window.</p></body></html>");
    } else {
      onCallback(new Error("No code from GOG"));
      res.status(400).send("GOG authentication failed: No code");
    }
  });

  return new Promise((resolve, reject) => {
    const server = app.listen(AUTH_PORT, "127.0.0.1", () => {
      resolve(server);
    });
    server.on("error", reject);
  });
}

module.exports = { createAuthServer, AUTH_PORT };
