type KPIData = {
  totalPreorders: number;
  completedTrips: number;
  cancelledTrips: number;
  noShowCount: number;
  avgFleetLoad: number;
};

const number = new Intl.NumberFormat("ru-RU");
const percent = new Intl.NumberFormat("ru-RU", {
  style: "percent",
  maximumFractionDigits: 1,
});

export default function KPI({ data, demoCount }: { data: KPIData; demoCount: number }) {
  function share(value: number) {
    return data.totalPreorders > 0
      ? `${percent.format(value / data.totalPreorders)} от предзаказов`
      : "Нет предзаказов";
  }

  const metrics = [
    ["Предзаказы на рейсы", number.format(data.totalPreorders), "За выбранную дату"],
    ["Демозаказы", number.format(demoCount), "В этом браузере"],
    ["Выполнено", number.format(data.completedTrips), "Рейсов за смену"],
    ["Отмены", number.format(data.cancelledTrips), share(data.cancelledTrips)],
    ["Неявки", number.format(data.noShowCount), share(data.noShowCount)],
    ["Загрузка мест", percent.format(data.avgFleetLoad / 100), "По завершённым рейсам"],
  ];

  return (
    <dl className="kpi-grid" aria-label="Ключевые показатели">
      {metrics.map(([label, value, detail]) => (
        <div className="kpi-card" key={label}>
          <dt>{label}</dt>
          <dd>{value}</dd>
          <dd className="kpi-card__detail">{detail}</dd>
        </div>
      ))}
    </dl>
  );
}