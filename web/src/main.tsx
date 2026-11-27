import React from "react";
import ReactDOM from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import App from "./App";
import { PeopleProvider } from "./lib/people";
import { syncPush } from "./lib/push";
import "./index.css";

syncPush();

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <BrowserRouter>
      <PeopleProvider>
        <App />
      </PeopleProvider>
    </BrowserRouter>
  </React.StrictMode>,
);
