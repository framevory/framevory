import "./i18n";
import "./styles.css";

import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import { App } from "./app/App";
import { startTheme } from "./lib/theme";

const container = document.getElementById("root");
if (!container) throw new Error("Root element #root is missing");

startTheme();
createRoot(container).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
