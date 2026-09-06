import { useQuery } from "@tanstack/react-query";
import { useNavigate, useParams } from "react-router-dom";
import { api, type Me, type Seat } from "../lib/api";
import { ArrowLeft } from "../lib/icons";
import { timeHM, dayLabel } from "../lib/format";
import { useOrgTz } from "../lib/cabinet";
import { ShiftCard, StatusPill } from "../components/ShiftCard";
import { REASON_TEXT, SOURCE_TEXT, STATUS_TONE, warningLabel } from "../components/labels";
import { Skeleton } from "../components/EmptyState";
import { ErrorText } from "../lib/ui";

export default function SeatPage({ me }: { me: Me }) {
  const { seatId } = useParams();
  const navigate = useNavigate();
  const tz = useOrgTz();
  const seat = useQuery({ queryKey: ["seat", seatId], queryFn: () => api.get<Seat>(`/seats/${seatId}`), enabled: Boolean(seatId) });
  if (seat.isLoading) return <Skeleton count={2} />;
  if (seat.error || !seat.data) return <ErrorText error={seat.error} />;
  const history = seat.data.history ?? [];
  return (
    <>
      <button className="ghost" style={{ paddingLeft: 0 }} onClick={() => navigate(-1)}><ArrowLeft /> Назад</button>
      <h1>Место {seat.data.position}</h1>
      <ShiftCard seat={seat.data} />
      <h2>История</h2>
      {history.length === 0 && <p className="meta">{me.role === "guard" ? "История чужого места скрыта." : "Версий нет."}</p>}
      <div className="timeline">
        {[...history].reverse().map((v) => (
          <div key={v.version_no} className={`step ${STATUS_TONE[v.status]}`}>
            <div className="row"><StatusPill status={v.status} /><span className="meta">v{v.version_no} · {SOURCE_TEXT[v.source] ?? v.source}</span></div>
            <div className="meta">{dayLabel(v.created_at, tz)}, {timeHM(v.created_at, tz)}</div>
            {v.reason_code && <div className="meta">Причина: {REASON_TEXT[v.reason_code] ?? v.reason_code}</div>}
            {v.comment && <div>«{v.comment}»</div>}
            {v.rule_warnings.length > 0 && <div className="row">{v.rule_warnings.map((w) => <span key={w} className="pill warn">{warningLabel(w)}</span>)}</div>}
          </div>
        ))}
      </div>
    </>
  );
}
