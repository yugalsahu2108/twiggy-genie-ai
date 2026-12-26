import styles from "./order-swoosh.module.css";

export default function OrderSwoosh({ animate = true }: { animate?: boolean }) {
  return (
    <svg viewBox="0 0 320 96" aria-hidden="true" className={`${styles.scene} ${animate ? styles.play : ""}`}
      fill="none" strokeLinecap="round" strokeLinejoin="round">
      <g className={styles.road} stroke="#c2adef" strokeWidth="2">
        <path d="M0 78h320M28 84h38m13 0h8m113 0h78"/>
        <path d="M0 72h54m-19-5h13m180 5h92" opacity=".5"/>
      </g>
      <g className={styles.ride}>
        <g className={styles.wind} strokeWidth="3">
          <path stroke="#9673f7" d="M-113 41h98m-121 16h121m-36 10h40"/>
          <path stroke="#f9a22e" d="M-91 49h64m-68 18h24"/>
        </g>
        <ellipse cx="45" cy="78" rx="44" ry="3" fill="#361b761a"/>
        {[19, 74].map(x => <g key={x}>
          <circle cx={x} cy="66" r="12" fill="#30224e"/>
          <circle cx={x} cy="66" r="6" fill="#ede8ff"/>
          <path className={styles.wheel} d={`M${x - 4} 66h8m-4-4v8`} stroke="#8066be" strokeWidth="2"/>
        </g>)}
        <path fill="#7045cf" d="M3 62q-1-16 18-17h17l9 14h10l6-19h6l10 15-6 2-8-7-2 11q-1 6-7 6H34q-2-15-19-12l-5 7Z"/>
        <path d="m74 66-9-29H54" stroke="#3d2365" strokeWidth="4"/>
        <path d="M62 58q9-11 23-1" stroke="#9169f3" strokeWidth="6"/>
        <path d="M16 45h23" stroke="#30194f" strokeWidth="6"/>
        <rect x="2" y="23" width="24" height="20" rx="4" fill="#ffb43d"/>
        <path d="M14 26q0 7 7 7-7 0-7 7 0-7-7-7 7 0 7-7" fill="white"/>
        <path d="M35 42h14l-2 14h7" stroke="#332354" strokeWidth="7"/>
        <path d="M29 42q0-17 12-20l9 4-8 16" fill="#6c40c9"/>
        <path d="m42 27 7 10h10" stroke="#ac86ff" strokeWidth="6"/>
        <circle cx="46" cy="17" r="9" fill="#edab76"/>
        <path d="M34 19C31 5 51 1 56 14H44v7h-9Z" fill="#5330ab"/>
        <path d="M43 14h15" stroke="#35215c" strokeWidth="3"/>
        <circle cx="68" cy="36" r="4" fill="#ffba44"/>
      </g>
      <g className={styles.burst} strokeWidth="4">
        <path stroke="#ffb031" d="m108 26-8-5m113 47 10 4M185 12l4-6M118 76l-5 7"/>
        <path stroke="#946bfb" d="M104 55H88m119-28 10-8M135 13l-4-7m67 67 4 7"/>
        <circle cx="224" cy="47" r="3" fill="#269b79"/>
        <circle cx="92" cy="37" r="3" fill="#ffbb4f"/>
      </g>
      <g className={styles.badge}>
        <circle cx="160" cy="48" r="38" fill="#e3d9ff"/>
        <circle cx="160" cy="48" r="30" fill="#6740c8"/>
        <path className={styles.tick} d="m146 48 10 10 19-21" stroke="white" strokeWidth="5" pathLength="1"/>
      </g>
    </svg>
  );
}
