"use client";

import { useEffect, useState } from "react";
import { api, connectionsFromCredentials, type BrokerCred } from "../lib/api";

interface Props {
  /** where the full "Connect broker" page lives, e.g. "/brokers" */
  href?: string;
  /** poll interval ms (0 = no polling) */
  pollMs?: number;
}

type Health = "checking" | "live" | "reconnect" | "off";

/** A session counts as live only while its token is valid and not past its expiry. */
function isLive(c: BrokerCred, now: number): boolean {
  if (!c.token_expires_at) return false;
  if (c.token_status && c.token_status !== "valid") return false;
  const exp = Date.parse(c.token_expires_at);
  return Number.isNaN(exp) || exp > now;
}

export default function BrokerStatusWidget({ href = "/brokers", pollMs = 60000 }: Props) {
  const [creds, setCreds] = useState<BrokerCred[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let alive = true;
    const load = () =>
      api.brokers.credentials()
        .then(({ credentials }) => alive && setCreds(credentials || []))
        .catch(() => {});
    load().finally(() => setLoading(false));
    if (pollMs > 0) {
      const t = setInterval(load, pollMs);
      return () => { alive = false; clearInterval(t); };
    }
    return () => { alive = false; };
  }, [pollMs]);

  const linked = creds.filter(c => c.is_active);
  const now = Date.now();
  const live = linked.filter(c => isLive(c, now));
  // Until the first answer arrives we don't know, so say so instead of "Link broker".
  const health: Health = loading
    ? "checking"
    : live.length > 0 ? "live" : linked.length > 0 ? "reconnect" : "off";

  const color =
    health === "live" ? "var(--cyan)" : health === "reconnect" ? "var(--amber)" : "var(--text-faint)";
  const label =
    health === "live"
      ? `${live.length} broker${live.length > 1 ? "s" : ""} live`
      : health === "reconnect"
      ? "Reconnect broker"
      : health === "checking"
      ? "Checking broker…"
      : "Link broker";

  return (
    <a
      href={href}
      style={{
        display: "inline-flex",
        alignItems: "center",
        gap: 8,
        padding: "6px 12px",
        borderRadius: 999,
        fontFamily: 'var(--font-sans)',
        fontStyle: "normal",
        fontSize: "var(--text-sm)",
        fontWeight: 500,
        textDecoration: "none",
        color: color,
        background: "rgba(255,255,255,0.03)",
        border: `1px solid ${color}44`,
        backdropFilter: "blur(12px)",
        WebkitBackdropFilter: "blur(12px)",
      }}
    >
      <span
        style={{
          width: "var(--dot-size)",
          height: "var(--dot-size)",
          borderRadius: "50%",
          background: color,
          boxShadow: `0 0 var(--dot-glow) ${color}`,
        }}
      />
      {label}
    </a>
  );
}
