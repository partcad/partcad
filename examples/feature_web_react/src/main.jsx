import "@fontsource/b612/400.css";
import "@fontsource/b612/700.css";
import "@fontsource/ibm-plex-mono/400.css";
import "@partcad/react-prerendered/styles.css";
import "./site.css";

import { createRoot } from "react-dom/client";
import { HashRouter, Link, Navigate, Route, Routes } from "react-router";

import Examples from "./Examples";
import Home from "./Home";
import { DOCS, GITHUB } from "./links";

// The address of a page is after the '#', because a static host has one file to
// serve: GitHub Pages would answer '/repository/...' with "404".
createRoot(document.getElementById("root")).render(
  <HashRouter>
    <header className="bar">
      <Link to="/" className="name">
        PartCAD
      </Link>
      <nav>
        <Link to="/repository">Examples</Link>
        <a href={DOCS}>Documentation</a>
        <a href={GITHUB}>GitHub</a>
      </nav>
    </header>
    <Routes>
      <Route path="/" element={<Home />} />
      <Route path="/repository/*" element={<Examples />} />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  </HashRouter>,
);
