import { plural } from "../lib/format";

export function StatTiles({ shifts, hours, nightHours, month }: { shifts: number; hours: number; nightHours: number; month: string }) {
  return (
    <>
      <div className="between"><h2 style={{ margin: 0 }}>{month}</h2><span className="meta">смены месяца</span></div>
      <div className="tiles" style={{ marginTop: 10 }}>
        <div className="tile"><div className="v">{shifts}</div><div className="k">{plural(shifts, ["смена", "смены", "смен"])}</div></div>
        <div className="tile"><div className="v">{hours}<small>ч</small></div><div className="k">на постах</div></div>
        <div className="tile"><div className="v">{nightHours}<small>ч</small></div><div className="k">ночных</div></div>
      </div>
    </>
  );
}
