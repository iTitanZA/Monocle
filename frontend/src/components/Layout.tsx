import { Outlet, NavLink } from "react-router-dom";
import MarketplaceSubmenu from "./MarketplaceSubmenu";

export default function Layout({ children }: { children?: React.ReactNode }) {
  return (
    <div style={{ display: "flex", height: "100vh" }}>
      <aside
        style={{
          width: 200,
          background: "var(--surface-walnut)",
          borderRight: "1px solid var(--border-subtle)",
          padding: "1rem 0",
          display: "flex",
          flexDirection: "column",
          height: "100%",
          overflow: "hidden",
        }}
      >
        <nav style={{ display: "flex", flexDirection: "column", gap: "0.25rem", flex: 1, overflowY: "auto" }}>
          <NavLink
            to="/"
            end
            style={({ isActive }) => ({
              padding: "0.75rem 1rem",
              color: isActive ? "var(--accent-brass)" : "var(--text-cream)",
              textDecoration: "none",
              borderLeft: isActive ? "3px solid var(--accent-brass)" : "3px solid transparent",
            })}
          >
            Library
          </NavLink>
          <MarketplaceSubmenu />
          <NavLink
            to="/settings"
            style={({ isActive }) => ({
              padding: "0.75rem 1rem",
              color: isActive ? "var(--accent-brass)" : "var(--text-cream)",
              textDecoration: "none",
              borderLeft: isActive ? "3px solid var(--accent-brass)" : "3px solid transparent",
            })}
          >
            Settings
          </NavLink>
        </nav>
        <button
          onClick={() => window.monocleApi?.quitApp()}
          style={{
            margin: "0.5rem 1rem",
            padding: "0.5rem",
            background: "transparent",
            border: "1px solid var(--border-subtle)",
            borderRadius: 4,
            color: "var(--text-cream)",
            cursor: "pointer",
            fontSize: "0.85rem",
            opacity: 0.8,
          }}
          onMouseEnter={(e) => (e.currentTarget.style.opacity = "1")}
          onMouseLeave={(e) => (e.currentTarget.style.opacity = "0.8")}
        >
          Exit Monocle
        </button>
      </aside>
      <main style={{ flex: 1, padding: "1.5rem", overflow: "auto" }}>
        {children ?? <Outlet />}
      </main>
    </div>
  );
}
