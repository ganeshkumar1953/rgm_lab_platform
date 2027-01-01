import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { DemoAuthProvider } from "./context/DemoAuthContext.jsx";
import LoginPage from "./pages/LoginPage.jsx";
import RolePlaceholderPage from "./pages/RolePlaceholderPage.jsx";

export default function App() {
  return (
    <DemoAuthProvider>
      <BrowserRouter>
        <Routes>
          <Route path="/" element={<LoginPage />} />
          <Route path="/student" element={<RolePlaceholderPage role="student" />} />
          <Route path="/faculty" element={<RolePlaceholderPage role="faculty" />} />
          <Route path="/hod" element={<RolePlaceholderPage role="hod" />} />
          <Route path="/admin" element={<RolePlaceholderPage role="admin" />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </BrowserRouter>
    </DemoAuthProvider>
  );
}
