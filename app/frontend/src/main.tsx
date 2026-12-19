import { useState } from "react";
import { createRoot } from "react-dom/client";
import { Layout } from "./components/Layout";
import { Boundary } from "./components/Boundary";
import { Chat } from "./pages/Chat";
import { Documents } from "./pages/Documents";
import { DataExplorer } from "./pages/DataExplorer";
import { Dashboard } from "./pages/Dashboard";
import { Workbench } from "./pages/Workbench";
import { identities, type Identity } from "./types";
import "./styles.css";
function App() {
  const page = document.body.dataset.page || "chat";
  const [user, setUser] = useState<Identity>(() => {
    try {
      return (
        identities.find(
          (u) => u.id === localStorage.getItem("lanesure-identity"),
        ) || identities[0]
      );
    } catch {
      return identities[0];
    }
  });
  function change(u: Identity) {
    setUser(u);
    try {
      localStorage.setItem("lanesure-identity", u.id);
    } catch {
      /* storage can be disabled */
    }
  }
  return (
    <Layout page={page} user={user} onUser={change}>
      <Boundary key={page + user.id}>
        {page === "documents" ? (
          <Documents user={user} />
        ) : page === "data" ? (
          <DataExplorer user={user} />
        ) : page === "dashboard" ? (
          <Dashboard user={user} />
        ) : page === "workbench" ? (
          <Workbench user={user} />
        ) : (
          <Chat user={user} />
        )}
      </Boundary>
    </Layout>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
