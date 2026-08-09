import { Routes, Route } from "react-router-dom";
import Layout from "./components/Layout";
import Library from "./pages/Library";
import Settings from "./pages/Settings";
import Marketplace from "./pages/Marketplace";
import SiteListing from "./pages/SiteListing";
import FitGirlSite from "./pages/FitGirlSite";

function App() {
  return (
    <Layout>
      <Routes>
        <Route path="/" element={<Library />} />
        <Route path="/settings" element={<Settings />} />
        <Route path="/marketplace" element={<Marketplace />} />
        <Route path="/marketplace/sites/fitgirl" element={<FitGirlSite />} />
        <Route path="/marketplace/sites/:siteId" element={<SiteListing />} />
      </Routes>
    </Layout>
  );
}

export default App;
