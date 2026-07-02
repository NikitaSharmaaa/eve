/**
 * AuthSuccessPage.jsx
 * -------------------
 * Google redirects here after login with the JWT token as a query param:
 *   /auth/success?token=xxxxx
 *
 * Reads the token, saves it, redirects to home.
 * If no token, goes back to root (which shows the login screen).
 */

import { useEffect } from "react";
import { useNavigate } from "react-router-dom";
import { setToken } from "../lib/api";

export default function AuthSuccessPage() {
  const navigate = useNavigate();

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const token  = params.get("token");

    if (token) {
      setToken(token);
    }
    // Always go to root — if token was set, App.jsx will load the profile.
    // If no token, App.jsx will show the login screen.
    navigate("/", { replace: true });
  }, [navigate]);

  return (
    <div style={{
      display:        "flex",
      justifyContent: "center",
      alignItems:     "center",
      height:         "100vh",
      flexDirection:  "column",
      gap:            "16px",
      fontFamily:     "sans-serif",
      color:          "#666",
    }}>
      <div style={{ fontSize: "32px" }}>💜</div>
      <p>Signing you in…</p>
    </div>
  );
}