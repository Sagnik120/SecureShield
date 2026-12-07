import { useEffect, useState } from "react";
import { Route, Routes } from "react-router-dom";
import { api } from "./api.js";

function Home() {
  const [status, setStatus] = useState("checking...");

  useEffect(() => {
    api("/api/health").then((d) => setStatus(d.status)).catch(() => setStatus("unreachable"));
  }, []);

  return (
    <main>
      <h1>SecureShield</h1>
      <p>API status: {status}</p>
    </main>
  );
}

export default function App() {
  const commit = (window.APP_CONFIG || {}).commit || "dev";
  return (
    <>
      <Routes>
        <Route path="*" element={<Home />} />
      </Routes>
      <footer>Build {commit}</footer>
    </>
  );
}
