import { Outlet, NavLink } from "react-router-dom";

export default function Layout({ children }: { children?: React.ReactNode }) {
  return (
    <div style={{ display: "flex", minHeight: "100vh" }}>
      <aside
        style={{
          width: 200,
          background: "var(--surface-walnut)",
          borderRight: "1px solid var(--border-subtle)",
          padding: "1rem 0",
        }}
      >
        <nav style={{ display: "flex", flexDirection: "column", gap: "0.25rem" }}>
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
          <NavLink
            to="/marketplace"
            style={({ isActive }) => ({
              padding: "0.75rem 1rem",
              color: isActive ? "var(--accent-brass)" : "var(--text-cream)",
              textDecoration: "none",
              borderLeft: isActive ? "3px solid var(--accent-brass)" : "3px solid transparent",
            })}
          >
            Marketplace
          </NavLink>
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
      </aside>
      <main style={{ flex: 1, padding: "1.5rem", overflow: "auto" }}>
        {children ?? <Outlet />}
      </main>
    </div>
  );
}
