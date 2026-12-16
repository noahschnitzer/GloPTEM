import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { Launcher } from "./Setup";
import { Toasts } from "./Toasts";
import { Tooltips } from "./Tooltips";
import "./style.css";
import "./chrome.css";

const root = document.getElementById("root");
if (root)
  createRoot(root).render(
    <StrictMode>
      <Launcher />
      <Tooltips />
      <Toasts />
    </StrictMode>,
  );
