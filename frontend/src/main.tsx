import React from "react";
import ReactDOM from "react-dom/client";
import { Auth0Root } from "./components/Auth0Bridge";
import "./index.css";

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <Auth0Root />
  </React.StrictMode>
);
