export type DemandPoint = {
  hour: string;
  demand: number;
  demo?: number;
};

export default function DemandChart({ data }: { data: DemandPoint[] }) {
  const maxDemand = Math.max(...data.map((item) => item.demand + (item.demo ?? 0)), 1);
  const hasOrders = data.some((item) => item.demand || item.demo);
  return (
    <div className="dashboard-chart-card">
      <div className="chart-header">
        <div>
          <h3>Заказы по времени посадки</h3>
          <p>Ожидающие оплаты и подтверждённые заказы за выбранную дату</p>
        </div>
        <div className="chart-legend">
          <span className="legend-item"><span className="legend-color shift-color-server" /> На рейсы</span>
          <span className="legend-item"><span className="legend-color shift-color-demo" /> Демо в этом браузере</span>
        </div>
      </div>
      {hasOrders ? (
        <div className="demand-bars-container shift-demand-bars" aria-label="Количество заказов по часам">
          {data.map((item, index) => {
            const demo = item.demo ?? 0;
            const count = item.demand + demo;
            const caption = item.hour + " · На рейсы: " + item.demand + ", демо: " + demo;
            return (
              <div key={item.hour} className="demand-bar-col" title={caption} aria-label={caption}>
                <span className="demand-bar-val">{count || ""}</span>
                <div className="demand-bar-track">
                  <div className="shift-color-server" style={{ height: item.demand / maxDemand * 100 + "%" }} />
                  <div className="shift-color-demo" style={{ height: demo / maxDemand * 100 + "%" }} />
                </div>
                <span className="demand-bar-label">{index % 3 === 0 ? item.hour : ""}</span>
              </div>
            );
          })}
        </div>
      ) : <p className="shift-chart-empty">На выбранную дату активных заказов пока нет.</p>}
    </div>
  );
}
