import { Routes, Route } from "react-router-dom";
import Layout from "./components/Layout";
import Library from "./pages/Library";
import Settings from "./pages/Settings";
import Marketplace from "./pages/Marketplace";

function App() {
  return (
    <Layout>
      <Routes>
        <Route path="/" element={<Library />} />
        <Route path="/settings" element={<Settings />} />
        <Route path="/marketplace" element={<Marketplace />} />
      </Routes>
    </Layout>
  );
}

export default App;
