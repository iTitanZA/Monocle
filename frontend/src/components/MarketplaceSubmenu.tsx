import { useEffect, useState } from "react";
import { NavLink, useLocation } from "react-router-dom";

interface SiteConfig {
  site_id: string;
  display_name: string;
  active: boolean;
}

const navItemStyle = (isActive: boolean) => ({
  padding: "0.75rem 1rem",
  color: isActive ? "var(--accent-brass)" : "var(--text-cream)",
  textDecoration: "none",
  borderLeft: isActive ? "3px solid var(--accent-brass)" : "3px solid transparent",
});

const submenuItemStyle = (isActive: boolean) => ({
  padding: "0.5rem 1rem 0.5rem 2rem",
  color: isActive ? "var(--accent-brass)" : "var(--text-cream)",
  textDecoration: "none",
  borderLeft: isActive ? "3px solid var(--accent-brass)" : "3px solid transparent",
  fontSize: "0.9rem",
});

export default function MarketplaceSubmenu() {
  const [sites, setSites] = useState<SiteConfig[]>([]);
  const [expanded, setExpanded] = useState(false);
  const location = useLocation();

  useEffect(() => {
    const api = window.monocleApi;
    if (!api) return;
    api.getMarketplaceSites().then((result) => {
      const activeSites = (result || []).filter((s) => s.active);
      setSites(activeSites);
    }).catch((err) => {
      console.error("Failed to load marketplace sites:", err);
      setSites([]);
    });
  }, []);

  const isMarketplaceActive = location.pathname.startsWith("/marketplace");

  // Zero sites: render as a direct link with no expand control
  if (sites.length === 0) {
    return (
      <NavLink
        to="/marketplace"
        style={({ isActive }) => navItemStyle(isActive)}
      >
        Marketplace
      </NavLink>
    );
  }

  // Sites available: render expandable/collapsible submenu
  return (
    <div>
      <button
        onClick={() => setExpanded((prev) => !prev)}
        style={{
          ...navItemStyle(isMarketplaceActive),
          background: "none",
          border: "none",
          width: "100%",
          textAlign: "left",
          cursor: "pointer",
          fontSize: "inherit",
          fontFamily: "inherit",
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
        }}
      >
        <span>Marketplace</span>
        <span style={{ fontSize: "0.7rem", opacity: 0.7 }}>
          {expanded ? "▾" : "▸"}
        </span>
      </button>
      {expanded && (
        <div style={{ display: "flex", flexDirection: "column" }}>
          <NavLink
            to="/marketplace"
            end
            style={({ isActive }) => submenuItemStyle(isActive)}
          >
            Deals
          </NavLink>
          {sites.map((site) => (
            <NavLink
              key={site.site_id}
              to={`/marketplace/sites/${site.site_id}`}
              style={({ isActive }) => submenuItemStyle(isActive)}
            >
              {site.display_name}
            </NavLink>
          ))}
        </div>
      )}
    </div>
  );
}
