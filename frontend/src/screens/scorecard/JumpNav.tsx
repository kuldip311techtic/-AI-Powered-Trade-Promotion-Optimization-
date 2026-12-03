// Small in-page menu so a long scorecard is easy to move around.
const LINKS = [
  ["sc-summary", "Summary"],
  ["sc-promotions", "Promotions"],
  ["sc-chart", "Weekly chart"],
  ["cuts-h", "Groups"],
  ["ro-h", "Readout"],
] as const;

export function JumpNav() {
  return (
    <nav className="jump-nav screen-only" aria-label="On this page">
      {LINKS.map(([id, label]) => (
        <button key={id} type="button" className="jump-link" onClick={() => document.getElementById(id)?.scrollIntoView({ behavior: "smooth", block: "start" })}>
          {label}
        </button>
      ))}
    </nav>
  );
}
