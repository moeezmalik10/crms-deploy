import { API_BASE, GUACAMOLE_URL } from "../../src/config";
import { useEffect, useState } from "react";

// Remote Link: shows how to reach the PC of the student's latest Remote session.
// Workspace sessions show the private https address and a one-time password of a sandboxed
// VS Code that runs on a pool device; older VM sessions show their browser link.

function CopyField({ label, value }) {
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try { await navigator.clipboard.writeText(value); setCopied(true); setTimeout(() => setCopied(false), 1500); } catch { /* ignore */ }
  };
  return (
    <div className="w-full">
      <div className="text-xs text-gray-500 mb-1">{label}</div>
      <div className="flex items-center gap-2">
        <div className="flex-1 bg-gray-100 rounded-lg px-3 py-2 font-mono text-lg tracking-wider break-all">{value}</div>
        <button onClick={copy} className="px-3 py-2 rounded-lg bg-gray-800 text-white text-sm shrink-0">
          {copied ? "Copied" : "Copy"}
        </button>
      </div>
    </div>
  );
}

// The address of a running session is only handed out by this call, which also writes the
// access log entry. Returns the link, or null with a message.
async function fetchSessionLink(taskId) {
  const res = await fetch(`${API_BASE}/tasks/${taskId}/open`, {
    headers: { Authorization: `Bearer ${localStorage.getItem("token")}` },
  });
  const data = await res.json().catch(() => ({}));
  return res.ok ? { link: data.link } : { error: data.error || "Could not open the session" };
}

export default function StudentRemoteLink() {
  const username = localStorage.getItem("username");
  const [session, setSession] = useState(null);
  const [loading, setLoading] = useState(true);
  const [now, setNow] = useState(Date.now());
  // R4's Guacamole gateway (see guacamole/README.md) - idle until the student explicitly asks
  // for it, not fetched on every 5s poll: a token is only valid for this one session and there's
  // no point minting a fresh one nobody's about to use.
  const [ssh, setSsh] = useState({ status: "idle", token: null, error: null });
  const [openError, setOpenError] = useState("");

  const openSession = async (copyOnly) => {
    setOpenError("");
    const r = await fetchSessionLink(session.id);
    if (r.error) { setOpenError(r.error); return; }
    const url = r.link.startsWith("http") ? r.link : `http://${r.link}`;
    if (copyOnly) { try { await navigator.clipboard.writeText(url); } catch { /* ignore */ } }
    else window.open(url, "_blank", "noopener,noreferrer");
  };

  async function fetchSession() {
    if (!username) return;
    try {
      const res = await fetch(`${API_BASE}/tasks/my/${username}`, {
        headers: { Authorization: `Bearer ${localStorage.getItem("token")}` },
      });
      const data = await res.json();
      if (Array.isArray(data)) {
        const remoteTask = data.filter((s) => s.mode === "remote").sort((a, b) => b.id - a.id)[0];
        setSession(remoteTask || null);
      }
    } catch (err) {
      console.error("Failed to fetch remote session", err);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    fetchSession();
    const interval = setInterval(fetchSession, 5000);
    const tick = setInterval(() => setNow(Date.now()), 1000);
    return () => { clearInterval(interval); clearInterval(tick); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [username]);

  // A fetched SSH token is only good for the session it was issued for - drop it the moment
  // the displayed session changes (a new request, or this one ending), rather than show a
  // stale token or error next to a different session.
  useEffect(() => {
    setSsh({ status: "idle", token: null, error: null });
  }, [session?.id]);

  const fetchSshToken = async () => {
    if (!session) return;
    setSsh({ status: "loading", token: null, error: null });
    try {
      const res = await fetch(`${API_BASE}/tasks/${session.id}/guacamole-token`, {
        headers: { Authorization: `Bearer ${localStorage.getItem("token")}` },
      });
      const data = await res.json();
      if (!res.ok) {
        setSsh({ status: "error", token: null, error: data.error || "Could not get an SSH connection" });
        return;
      }
      setSsh({ status: "ready", token: data.token, error: null });
    } catch {
      setSsh({ status: "error", token: null, error: "Could not reach the server" });
    }
  };

  const statusStyles = {
    pending: "bg-orange-100 text-orange-600",
    allocated: "bg-sky-100 text-sky-600",
    starting: "bg-sky-100 text-sky-600",
    running: "bg-green-100 text-green-700",
    completed: "bg-gray-200 text-gray-700",
    failed: "bg-red-100 text-red-700",
  };

  const statusText = {
    pending: "Waiting for a free PC",
    allocated: "Device found - preparing your workspace",
    starting: "Preparing your workspace...",
    running: "Workspace ready",
    completed: "Session finished",
    failed: "Session failed",
  };

  if (loading) {
    return (
      <div className="p-10 bg-gray-100 flex justify-center items-center w-full">
        <div className="bg-white p-6 rounded-xl shadow-lg">
          <h4 className="text-lg font-semibold animate-pulse">Checking remote session...</h4>
        </div>
      </div>
    );
  }

  if (!session) {
    return (
      <div className="p-10 bg-gray-100 flex justify-center items-center w-full">
        <div className="bg-white p-6 rounded-xl shadow-lg text-center max-w-md">
          <h4 className="text-lg font-semibold">No workspace yet</h4>
          <p className="text-sm text-gray-600 mt-2">Make a New Request with access mode <b>Workspace</b> to get a sandboxed slice of a pool device that you use from your browser.</p>
        </div>
      </div>
    );
  }

  const isWorkspace = session.vm_username === "workspace";
  const ends = session.expiry_time ? new Date(session.expiry_time).getTime() : null;
  const left = ends ? Math.max(0, Math.round((ends - now) / 1000)) : null;

  return (
    <div className="p-4 md:p-8 w-full">
      <div className="max-w-xl mx-auto bg-white rounded-xl shadow p-5 md:p-6 flex flex-col gap-4 text-left">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h4 className="font-semibold text-lg">{session.task_type || "Remote session"}</h4>
          <span className={`px-3 py-1 rounded-full text-xs font-semibold ${statusStyles[session.status] || ""}`}>
            {statusText[session.status] || session.status}
          </span>
        </div>

        <div className="text-sm text-gray-700">
          <b>Lab PC:</b> {session.assigned_pc || "-"}
          {session.status === "running" && left !== null && (
            <span className="ml-4"><b>Time left:</b> {Math.floor(left / 60)}:{String(left % 60).padStart(2, "0")}</span>
          )}
        </div>

        {session.status === "running" && isWorkspace && (
          <>
            {session.vm_password ? (
              <CopyField label="Password (works only during this session)" value={session.vm_password} />
            ) : (
              <p className="text-sm text-red-700">Log out and log in again to see the password.</p>
            )}
            <button onClick={() => openSession(false)} disabled={!session.has_link}
               className="px-4 py-2 bg-gray-900 hover:bg-black text-white rounded-md text-center font-semibold disabled:opacity-50">
              Open workspace
            </button>
            <button onClick={() => openSession(true)} disabled={!session.has_link}
               className="text-sm text-gray-600 underline text-left disabled:opacity-50">
              Copy the workspace address
            </button>
            {openError && <p className="text-sm text-red-700">{openError}</p>}
            <div className="bg-blue-50 border border-blue-200 rounded-lg p-4 text-sm text-blue-900">
              <p className="font-semibold mb-2">How it works</p>
              <ul className="list-disc ml-5 flex flex-col gap-1">
                <li>The workspace is VS Code in your browser, running in a sandbox on {session.assigned_pc}. It has C/C++ and Python.</li>
                <li>It uses only the CPU, memory and disk slice given to this request. The PC owner keeps working normally and cannot see your files.</li>
                <li>Download anything you want to keep before the time is up: the workspace and its files are deleted when the session ends.</li>
              </ul>
            </div>

            {GUACAMOLE_URL && (
              <div className="border border-gray-200 rounded-lg p-4 text-sm">
                <p className="font-semibold mb-2">SSH access (experimental)</p>
                {ssh.status === "idle" && (
                  <button
                    onClick={fetchSshToken}
                    className="px-4 py-2 bg-gray-800 hover:bg-black text-white rounded-md text-sm"
                  >
                    Get SSH connection
                  </button>
                )}
                {ssh.status === "loading" && <p className="text-gray-500">Requesting a connection...</p>}
                {ssh.status === "error" && (
                  <>
                    <p className="text-red-700 mb-2">{ssh.error}</p>
                    <button
                      onClick={fetchSshToken}
                      className="px-4 py-2 bg-gray-800 hover:bg-black text-white rounded-md text-sm"
                    >
                      Try again
                    </button>
                  </>
                )}
                {ssh.status === "ready" && (
                  <a
                    href={`${GUACAMOLE_URL}/#/?data=${encodeURIComponent(ssh.token)}`}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-block px-4 py-2 bg-gray-800 hover:bg-black text-white rounded-md text-sm"
                  >
                    Connect via SSH
                  </a>
                )}
              </div>
            )}
          </>
        )}

        {session.status === "running" && !isWorkspace && (
          <>
            <p className="text-sm"><b>Username:</b> {session.vm_username}</p>
            <p className="text-sm"><b>Password:</b> {session.vm_password || "(log in again to see it)"}</p>
            {session.has_link && (
              <button
                onClick={() => openSession(false)}
                className="mt-2 px-4 py-2 bg-blue-600 hover:bg-blue-700 text-white rounded-md text-center"
              >
                Connect Now
              </button>
            )}
            {openError && <p className="text-sm text-red-700">{openError}</p>}
          </>
        )}

        {(session.status === "pending" || session.status === "allocated" || session.status === "starting") && (
          <p className="text-sm text-gray-600">This page updates by itself. The address and password appear here as soon as the workspace is ready (the first one on a device can take a few minutes).</p>
        )}
      </div>
    </div>
  );
}
