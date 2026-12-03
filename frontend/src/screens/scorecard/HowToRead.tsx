// A short, plain-English guide to the words on the page. Open the first time, then one click away.
import { useState } from "react";

const KEY = "tpo.howto.closed";

export function HowToRead() {
  const [open, setOpen] = useState(() => localStorage.getItem(KEY) !== "1");
  return (
    <details
      className="card howto screen-only"
      open={open}
      onToggle={(e) => {
        const o = (e.currentTarget as HTMLDetailsElement).open;
        setOpen(o);
        localStorage.setItem(KEY, o ? "0" : "1");
      }}
      data-testid="how-to-read"
    >
      <summary>How to read this page</summary>
      <dl className="howto-grid">
        <div><dt>Baseline</dt><dd>What the product would normally have sold that week without a promotion.</dd></div>
        <div><dt>Extra units</dt><dd>Units sold above the baseline during the promotion (minus any dip right after it).</dd></div>
        <div><dt>Lift</dt><dd>Extra units as a percent of the baseline. +40% means 40% more than normal.</dd></div>
        <div><dt>ROI</dt><dd>Profit from the extra units, minus what the promotion cost, per $1 of trade spend. Above 0% the promotion paid for itself.</dd></div>
        <div><dt>Worked / Broke even / Lost money</dt><dd>The verdict from ROI: clearly positive, close to zero, or clearly negative.</dd></div>
        <div><dt>Blue underlined numbers</dt><dd>Click any of them to see exactly how it was calculated.</dd></div>
      </dl>
    </details>
  );
}
