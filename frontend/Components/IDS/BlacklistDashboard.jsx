import { IDS_BASE } from "../../src/config";
import React, { useEffect, useState } from "react";

export default function BlacklistDashboard() {
  const [blockedIPs, setBlockedIPs] = useState([]);
  const [suggested, setSuggested] = useState([]);

  useEffect(() => {
    fetchBlockedIPs();
    fetchSuggested();
  }, []);

  const fetchSuggested = async () => {
    try {
      const res = await fetch(`${IDS_BASE}/suggested-blocks`, {
        headers: {
          Authorization: `Bearer ${localStorage.getItem("token")}`
        }
      });
      const data = res.ok ? await res.json() : [];
      setSuggested(Array.isArray(data) ? data : []);
    } catch (error) {
      console.log("Error fetching suggested blocks:", error);
      setSuggested([]);
    }
  };

  const blockIP = async (ip) => {
    if (!window.confirm(`Block ${ip}? Logins from this address will be refused.`)) return;
    try {
      const res = await fetch(`${IDS_BASE}/block`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${localStorage.getItem("token")}`
        },
        body: JSON.stringify({ ip_address: ip })
      });

      if (!res.ok) {
        console.log("Error blocking IP: HTTP", res.status);
        return;
      }
      fetchBlockedIPs();
      fetchSuggested();
    } catch (error) {
      console.log("Error blocking IP:", error);
    }
  };

  const fetchBlockedIPs = async () => {
    try {
      const res = await fetch(`${IDS_BASE}/blacklisted`, {
        headers: {
          Authorization: `Bearer ${localStorage.getItem("token")}`
        }
      });

      if (!res.ok) {
        console.log("Error fetching blacklisted IPs: HTTP", res.status);
        setBlockedIPs([]);
        return;
      }
      const data = await res.json();
      setBlockedIPs(Array.isArray(data) ? data : []);
    } catch (error) {
      console.log("Error fetching blacklisted IPs:", error);
      setBlockedIPs([]);
    }
  };

  const unblockIP = async (ip) => {
    try {
      const res = await fetch(`${IDS_BASE}/unblock`, {
        method: "DELETE",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${localStorage.getItem("token")}`
        },
        body: JSON.stringify({
          ip_address: ip
        })
      });

      if (!res.ok) {
        console.log("Error unblocking IP: HTTP", res.status);
        return;
      }
      fetchBlockedIPs();
      fetchSuggested();
    } catch (error) {
      console.log("Error unblocking IP:", error);
    }
  };

  return (
    <div className="p-6">
      <h2 className="text-2xl font-bold mb-2">Waiting for review</h2>
      <p className="mb-4 text-sm">
        Addresses with 3 or more logged attacks. None is blocked until you press Block.
      </p>
      <div className="overflow-x-auto mb-10">
        <table className="min-w-full border border-gray-300">
          <thead>
            <tr className="border-b">
              <th className="p-3 text-left whitespace-nowrap">IP Address</th>
              <th className="p-3 text-left whitespace-nowrap">Attempts</th>
              <th className="p-3 text-left">Attack types</th>
              <th className="p-3 text-left whitespace-nowrap">Action</th>
            </tr>
          </thead>
          <tbody>
            {suggested.length > 0 ? (
              suggested.map((s) => (
                <tr key={s.ip_address} className="border-b">
                  <td className="p-3 whitespace-nowrap">{s.ip_address}</td>
                  <td className="p-3">{s.attempts}</td>
                  <td className="p-3">{s.attack_types.join(", ")}</td>
                  <td className="p-3 whitespace-nowrap">
                    <button
                      onClick={() => blockIP(s.ip_address)}
                      className="px-4 py-2 border rounded bg-red-500 hover:bg-red-600 border-none"
                    >
                      Block
                    </button>
                  </td>
                </tr>
              ))
            ) : (
              <tr>
                <td colSpan="4" className="p-4 text-center">Nothing to review</td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      <h1 className="text-3xl font-bold mb-6">
        Blacklisted IP Dashboard
      </h1>

      {/* Responsive Scroll Wrapper */}
      <div className="overflow-x-auto">
        <table className="min-w-full border border-gray-300">
          <thead>
            <tr className="border-b">
              <th className="p-3 text-left whitespace-nowrap">
                IP Address
              </th>
              <th className="p-3 text-left whitespace-nowrap">
                Blocked Time
              </th>
              <th className="p-3 text-left whitespace-nowrap">
                Action
              </th>
            </tr>
          </thead>

          <tbody>
            {blockedIPs.length > 0 ? (
              blockedIPs.map((ip) => (
                <tr key={ip.id} className="border-b">
                  <td className="p-3 whitespace-nowrap">
                    {ip.ip_address}
                  </td>

                  <td className="p-3 whitespace-nowrap">
                    {new Intl.DateTimeFormat("en-PK", {
                      timeZone: "Asia/Karachi",
                      dateStyle: "short",
                      timeStyle: "medium"
                    }).format(new Date(ip.created_at))}
                  </td>

                  <td className="p-3 whitespace-nowrap">
                    <button
                      onClick={() => unblockIP(ip.ip_address)}
                      className="px-4 py-2 border rounded bg-red-500 hover:bg-red-600 border-none"
                    >
                      Unblock
                    </button>
                  </td>
                </tr>
              ))
            ) : (
              <tr>
                <td colSpan="3" className="p-4 text-center">
                  No blacklisted IPs
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}