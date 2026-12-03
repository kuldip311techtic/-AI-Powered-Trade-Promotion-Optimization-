import React from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import { ModeProvider } from "./lib/mode";
import "./styles.css";

createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <ModeProvider>
      <App />
    </ModeProvider>
  </React.StrictMode>,
);
