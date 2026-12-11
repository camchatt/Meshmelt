import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import { StartupBoundary } from "./components/StartupBoundary";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <StartupBoundary scope="app"><App /></StartupBoundary>
  </StrictMode>
);
