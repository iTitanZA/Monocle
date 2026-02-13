const express = require("express");
const SteamAuth = require("node-steam-openid");

const AUTH_PORT = 38475;
const STEAM_API_KEY = process.env.STEAM_API_KEY || "";

function createAuthServer(onSteamCallback) {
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
        onSteamCallback(null, {
          platform_id: "steam",
          user_id: user.steamid,
          username: user.username || user.steamid,
        });
        res.send("<html><body><h1>Steam linked successfully!</h1><p>You can close this window.</p></body></html>");
      } else {
        onSteamCallback(new Error("No user from Steam"));
        res.status(400).send("Authentication failed");
      }
    } catch (err) {
      onSteamCallback(err);
      res.status(400).send("Authentication failed: " + (err.message || "unknown"));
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
