import React, { useEffect } from "react";

function App() {
  useEffect(() => {
    // ExamMind is served entirely by the Flask backend under /api
    window.location.replace("/api/");
  }, []);
  return (
    <div style={{
      minHeight: "100vh", display: "flex", alignItems: "center", justifyContent: "center",
      background: "linear-gradient(135deg,#0A66FF,#1E88E5,#64B5F6)", color: "white",
      fontFamily: "Poppins, Inter, sans-serif", flexDirection: "column"
    }}>
      <h1 style={{fontSize: 42, letterSpacing: "-0.02em"}}>ExamMind</h1>
      <p style={{opacity: 0.9, marginTop: 8}}>Loading AI-powered evaluation portal…</p>
      <a href="/api/" style={{marginTop: 24, color:"white", textDecoration:"underline"}} data-testid="continue-link">Continue to ExamMind</a>
    </div>
  );
}
export default App;
window.initDropzone = initDropzone;
window.showToast = showToast;
window.renderPie = renderPie;