import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { Launcher } from "./Setup";
import "./style.css";

const root = document.getElementById("root");
if (root) createRoot(root).render(<StrictMode><Launcher /></StrictMode>);
