import { useState } from "react";
import Editor, { loader } from "@monaco-editor/react";
import * as monaco from "monaco-editor";
import editorWorker from "monaco-editor/editor/editor.worker?worker";
import { TOKEN_KEY, runCode } from "./api.js";

// Bundle Monaco locally with Vite so it works without external CDN access
self.MonacoEnvironment = {
  getWorker() {
    return new editorWorker();
  },
};
loader.config({ monaco });

const DEFAULT_CODE = `print("Hello from College Lab Platform!")`;

export default function LabPage({ user, onLogout }) {
  const [code, setCode] = useState(DEFAULT_CODE);
  const [running, setRunning] = useState(false);
  const [output, setOutput] = useState(null); // { stdout, stderr, exit_code }
  const [requestError, setRequestError] = useState("");

  async function handleRun() {
    const token = localStorage.getItem(TOKEN_KEY);
    if (!token) {
      setRequestError("Session expired. Please log in again.");
      return;
    }

    setRunning(true);
    setRequestError("");
    setOutput(null);

    try {
      const result = await runCode(token, "python", code);
      setOutput(result);
    } catch (err) {
      setRequestError(err.message);
    } finally {
      setRunning(false);
    }
  }

  return (
    <div className="lab-page">
      {/* Top bar showing the signed-in user's name, role, and logout */}
      <header className="lab-header">
        <div className="lab-brand">
          <span className="lab-title">College Lab Platform</span>
          <span className="lab-user">
            {user.name} <span className="role-badge">{user.role}</span>
          </span>
        </div>
        <button type="button" className="header-logout-btn" onClick={onLogout}>
          Logout
        </button>
      </header>

      <main className="lab-main">
        {/* Editor toolbar */}
        <div className="lab-toolbar">
          <span className="lang-label">Python</span>
          <button
            type="button"
            className="run-btn"
            onClick={handleRun}
            disabled={running}
          >
            {running ? "Running..." : "Run"}
          </button>
        </div>

        {/* Monaco code editor (dark theme) */}
        <div className="editor-container">
          <Editor
            height="380px"
            defaultLanguage="python"
            theme="vs-dark"
            value={code}
            onChange={(value) => setCode(value ?? "")}
            options={{
              fontSize: 14,
              minimap: { enabled: false },
              scrollBeyondLastLine: false,
              automaticLayout: true,
            }}
          />
        </div>

        {/* Output panel below the editor */}
        <section className="output-panel">
          <div className="output-header">
            <span>Output</span>
            {output !== null && !running && (
              <span className="exit-code">Exit code: {output.exit_code}</span>
            )}
          </div>

          <div className="output-body">
            {running && <div className="output-status">Running...</div>}

            {!running && requestError && (
              <pre className="output-error">{requestError}</pre>
            )}

            {!running && !requestError && output === null && (
              <div className="output-status">Click Run to execute your code.</div>
            )}

            {!running && output !== null && (
              <>
                {output.stdout && (
                  <pre className="output-stdout">{output.stdout}</pre>
                )}
                {output.stderr && (
                  <pre className="output-error">{output.stderr}</pre>
                )}
                {!output.stdout && !output.stderr && (
                  <div className="output-status">(No output)</div>
                )}
              </>
            )}
          </div>
        </section>
      </main>
    </div>
  );
}
