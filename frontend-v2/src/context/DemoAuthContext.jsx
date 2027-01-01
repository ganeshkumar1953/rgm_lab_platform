import { createContext, useContext, useState } from "react";

const STORAGE_KEY = "rgmcet_v2_demo_auth";

const ROLE_DEFAULT_NAMES = {
  student: "Mekala Ganesh Kumar",
  faculty: "Dr. K. Suresh",
  hod: "Dr. P. Ramesh Babu",
  admin: "Portal Administrator",
};

const DemoAuthContext = createContext(null);

function loadStoredAuth() {
  try {
    const raw = sessionStorage.getItem(STORAGE_KEY);
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
}

export function DemoAuthProvider({ children }) {
  const [user, setUser] = useState(loadStoredAuth);

  function signIn({ role, identifier }) {
    const profile = {
      role,
      identifier: identifier.trim(),
      name: ROLE_DEFAULT_NAMES[role] || "Portal User",
    };
    setUser(profile);
    try {
      sessionStorage.setItem(STORAGE_KEY, JSON.stringify(profile));
    } catch {
      // ignore storage errors
    }
    return profile;
  }

  function signOut() {
    setUser(null);
    try {
      sessionStorage.removeItem(STORAGE_KEY);
    } catch {
      // ignore storage errors
    }
  }

  return (
    <DemoAuthContext.Provider value={{ user, signIn, signOut }}>
      {children}
    </DemoAuthContext.Provider>
  );
}

export function useDemoAuth() {
  const ctx = useContext(DemoAuthContext);
  if (!ctx) {
    throw new Error("useDemoAuth must be used inside DemoAuthProvider");
  }
  return ctx;
}
