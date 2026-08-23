import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../api";
import type { PortfolioOut, AlertRow } from "../api";
import TrendChart from "../components/TrendChart";

const krw = (n: number) => n.toLocaleString("ko-KR", { maximumFractionDigits: 0 });
// 시세·환율 조회 실패 행은 값이 null로 온다. 0으로 보이지 않게 "—"로 표시한다.
const krwOrDash = (n: number | null) => (n == null ? "—" : `₩${krw(n)}`);

export default function Dashboard() {
  const nav = useNavigate();
  const [data, setData] = useState<PortfolioOut | null>(null);
  const [loading, setLoading] = useState(false);
  const [alertCount, setAlertCount] = useState<Record<number, number>>({});

  const load = async () => setData(await api.portfolio());
  const refresh = async () => { setLoading(true); try { setData(await api.refresh()); } finally { setLoading(false); } };
  useEffect(() => {
    load();
    api.listAllAlerts().then((rows: AlertRow[]) => {
      const m: Record<number, number> = {};
      rows.forEach((r) => { if (r.enabled && !r.is_triggered) m[r.asset_id] = (m[r.asset_id] || 0) + 1; });
      setAlertCount(m);
    }).catch(() => {});
  }, []);

  if (!data) return <div className="p-6">불러오는 중…</div>;
  const s = data.summary;
  return (
    <div className="p-6 space-y-4">
      <div className="flex items-center justify-between">
        <h1 className="text-xl font-bold">포트폴리오</h1>
        <button onClick={refresh} disabled={loading}
          className="btn btn-primary disabled:opacity-50">
          {loading ? "갱신 중…" : "새로고침"}
        </button>
      </div>
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
        <div className="card">
          <div className="text-sm text-muted">총자산 (KRW)</div>
          <div className="text-2xl font-semibold">₩{krw(s.total_value_krw)}</div>
        </div>
        <div className="card">
          <div className="text-sm text-muted">총손익</div>
          <div className={`text-2xl font-semibold ${s.total_profit_loss_krw >= 0 ? "text-up" : "text-down"}`}>
            ₩{krw(s.total_profit_loss_krw)} ({s.total_profit_loss_pct.toFixed(2)}%)
          </div>
        </div>
        <div className="card">
          <div className="text-sm text-muted">현금 (KRW)</div>
          <div className="text-2xl font-semibold">₩{krw(s.total_cash_krw)}</div>
        </div>
      </div>
      <TrendChart />
      <div className="overflow-x-auto">
      <table className="w-full text-sm border-collapse whitespace-nowrap">
        <thead><tr className="border-b border-border text-left text-muted">
          <th className="py-2">종목</th><th>자산군</th><th>수량</th><th>평단</th><th>현재가</th>
          <th>평가액(KRW)</th><th>손익</th><th>비중</th><th></th>
        </tr></thead>
        <tbody>
          {data.positions.map((p) => (
            <tr key={p.asset_id} className="border-b border-border hover:bg-surface-2 cursor-pointer"
              onClick={() => nav(`/asset/${p.asset_id}`)}>
              <td className="py-2">{p.name} <span className="text-muted">{p.ticker}·{p.market}</span>
                {alertCount[p.asset_id] ? (
                  <span className="badge ml-2 cursor-pointer"
                    onClick={(e) => { e.stopPropagation(); nav("/alerts"); }}>🔔 {alertCount[p.asset_id]}</span>
                ) : null}
              </td>
              <td>{p.asset_class}</td>
              <td>{p.quantity}</td><td>{p.avg_price.toLocaleString()}</td>
              <td>{p.current_price == null ? "—" : p.current_price.toLocaleString()}</td>
              <td>{krwOrDash(p.value_krw)}</td>
              <td className={(p.profit_loss_krw ?? 0) >= 0 ? "text-up" : "text-down"}>
                {p.profit_loss_krw == null || p.profit_loss_pct == null ? "—"
                  : `₩${krw(p.profit_loss_krw)} (${p.profit_loss_pct.toFixed(1)}%)`}
              </td>
              <td>{p.weight_pct == null ? "—" : `${p.weight_pct.toFixed(1)}%`}</td>
              <td>{p.price_status !== "ok" && <span className="text-amber-600">⚠{p.price_status}</span>}</td>
            </tr>
          ))}
        </tbody>
      </table>
      </div>
      {data.cash.length > 0 && (
        <div>
          <h2 className="font-semibold mb-2">현금</h2>
          <div className="overflow-x-auto">
          <table className="w-full text-sm border-collapse whitespace-nowrap">
            <thead><tr className="border-b border-border text-left text-muted">
              <th className="py-2">통화</th><th>금액</th><th>라벨</th><th>평가액(KRW)</th><th>비중</th>
            </tr></thead>
            <tbody>
              {data.cash.map((c) => (
                <tr key={c.id} className="border-b border-border">
                  <td className="py-2">{c.currency}</td><td>{c.amount.toLocaleString()}</td>
                  <td>{c.label ?? "—"}</td><td>{krwOrDash(c.value_krw)}</td>
                  <td>{c.weight_pct == null ? "—" : `${c.weight_pct.toFixed(1)}%`}</td>
                </tr>
              ))}
            </tbody>
          </table>
          </div>
        </div>
      )}
      {data.allocation.length > 0 && (
        <div>
          <h2 className="font-semibold mb-2">자산군별 비중</h2>
          <div className="overflow-x-auto">
          <table className="w-full text-sm border-collapse whitespace-nowrap">
            <thead><tr className="border-b border-border text-left text-muted">
              <th className="py-2">자산군</th><th>평가액(KRW)</th><th>비중</th>
            </tr></thead>
            <tbody>
              {data.allocation.map((a) => (
                <tr key={a.asset_class} className="border-b border-border">
                  <td className="py-2">{a.asset_class}</td><td>₩{krw(a.value_krw)}</td><td>{a.weight_pct.toFixed(1)}%</td>
                </tr>
              ))}
            </tbody>
          </table>
          </div>
        </div>
      )}
    </div>
  );
}
