type IllustrationType = "profile" | "insights" | "dashboard";

export default function FeatureIllustration({ type }: { type: IllustrationType }) {
  if (type === "profile") {
    return (
      <svg className="feature-illustration" viewBox="0 0 320 104" fill="none" aria-hidden="true" focusable="false">
        <rect x="12" y="12" width="296" height="80" rx="9" className="illustration-panel" />
        <path d="M22 35h186M22 54h186M22 73h186" className="illustration-rule" />
        <path d="M80 22v58M145 22v58M210 22v58" className="illustration-rule" />
        <rect x="27" y="27" width="37" height="5" rx="2.5" className="illustration-bar-muted" />
        <rect x="88" y="27" width="43" height="5" rx="2.5" className="illustration-bar" />
        <rect x="154" y="27" width="39" height="5" rx="2.5" className="illustration-bar-muted" />
        <rect x="27" y="40" width="30" height="7" rx="3.5" className="illustration-bar-muted" />
        <rect x="88" y="40" width="37" height="7" rx="3.5" className="illustration-bar" />
        <circle cx="159" cy="43.5" r="4" className="illustration-missing" />
        <circle cx="176" cy="43.5" r="4" className="illustration-missing" />
        <rect x="27" y="59" width="44" height="7" rx="3.5" className="illustration-bar-muted" />
        <rect x="88" y="59" width="28" height="7" rx="3.5" className="illustration-bar" />
        <circle cx="182" cy="62.5" r="3.5" className="illustration-good" />
        <rect x="224" y="23" width="71" height="56" rx="6" className="illustration-card" />
        <path d="M235 66V56M248 66V47M261 66V52M274 66V38M287 66V44" className="illustration-column" />
        <path d="M233 70h57" className="illustration-rule" />
      </svg>
    );
  }

  if (type === "insights") {
    return (
      <svg className="feature-illustration" viewBox="0 0 320 104" fill="none" aria-hidden="true" focusable="false">
        <rect x="12" y="12" width="296" height="80" rx="9" className="illustration-panel" />
        <path d="m40 68 42-31 43 18 47-28" className="illustration-connector" />
        <circle cx="40" cy="68" r="5" className="illustration-node" />
        <circle cx="82" cy="37" r="5" className="illustration-node" />
        <circle cx="125" cy="55" r="5" className="illustration-node" />
        <circle cx="172" cy="27" r="5" className="illustration-node-active" />
        <rect x="188" y="20" width="107" height="62" rx="7" className="illustration-card" />
        <circle cx="201" cy="33" r="4" className="illustration-node-active" />
        <rect x="211" y="30" width="70" height="5" rx="2.5" className="illustration-bar" />
        <rect x="200" y="43" width="80" height="4" rx="2" className="illustration-bar-muted" />
        <rect x="200" y="51" width="67" height="4" rx="2" className="illustration-bar-muted" />
        <rect x="200" y="63" width="47" height="10" rx="5" className="illustration-chip" />
        <path d="m207 68 2 2 4-4" className="illustration-check" />
        <rect x="215" y="66" width="27" height="3" rx="1.5" className="illustration-chip-text" />
      </svg>
    );
  }

  return (
    <svg className="feature-illustration" viewBox="0 0 320 104" fill="none" aria-hidden="true" focusable="false">
      <rect x="12" y="12" width="296" height="80" rx="9" className="illustration-panel" />
      <rect x="22" y="21" width="59" height="21" rx="5" className="illustration-card" />
      <rect x="29" y="27" width="23" height="3" rx="1.5" className="illustration-bar-muted" />
      <rect x="29" y="33" width="38" height="5" rx="2.5" className="illustration-bar" />
      <rect x="88" y="21" width="59" height="21" rx="5" className="illustration-card" />
      <rect x="95" y="27" width="24" height="3" rx="1.5" className="illustration-bar-muted" />
      <rect x="95" y="33" width="32" height="5" rx="2.5" className="illustration-bar" />
      <rect x="154" y="21" width="59" height="21" rx="5" className="illustration-card" />
      <rect x="161" y="27" width="22" height="3" rx="1.5" className="illustration-bar-muted" />
      <rect x="161" y="33" width="34" height="5" rx="2.5" className="illustration-bar" />
      <rect x="22" y="49" width="191" height="33" rx="6" className="illustration-card" />
      <path d="M34 72h165" className="illustration-rule" />
      <path d="m39 68 24-7 23 4 25-15 24 7 23-10 25 3" className="illustration-connector" />
      <circle cx="111" cy="50" r="3" className="illustration-node-active" />
      <circle cx="158" cy="47" r="3" className="illustration-node-active" />
      <rect x="224" y="21" width="72" height="61" rx="6" className="illustration-card" />
      <path d="M234 70V56M247 70V48M260 70V60M273 70V43M286 70V36" className="illustration-column" />
      <path d="M232 74h56" className="illustration-rule" />
      <circle cx="286" cy="29" r="2.5" className="illustration-node-active" />
    </svg>
  );
}
