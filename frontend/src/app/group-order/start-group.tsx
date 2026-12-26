"use client";

import { useState } from "react";
import { groupRequest } from "./api";
import styles from "./group.module.css";

export default function StartGroup({ restaurant }: { restaurant: string }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function start() {
    setBusy(true);
    try {
      const { token } = await groupRequest<{ token: string }>("start", { restaurant_id: restaurant });
      window.location.assign("/group-order#group=" + token);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Try again.");
      setBusy(false);
    }
  }
  return <>
    <button className={styles.start} type="button" onClick={start} disabled={busy}>
      {busy ? "Starting…" : "Start a group order →"}
    </button>
    {error && <p role="alert">{error}</p>}
  </>;
}
