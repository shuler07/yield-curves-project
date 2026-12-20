import { useEffect, useState } from 'react';
import { BarChart3, LineChart as LineChartIcon, Play } from 'lucide-react';
import CurveExport from './CurveExport';
import DateSelector, { getMoscowDate } from './DateSelector';
import ScenarioSelector from './ScenarioSelector';
import YieldCurveChart from './YieldCurveChart';
import { fetchProcessedCurveByDate, formatRate, formatTenor, startEtl } from './yieldCurveApi';
import type { DashboardCurveData, EtlRun } from './yieldCurveApi';
import '../styles/Dashboard.css';

const etlMessages: Record<EtlRun['status'], string> = {
    success: 'ETL завершён. Кривые обновлены.',
    no_data: 'Нет данных на Мосбирже за выбранную дату.',
    failed: 'Ошибка ETL. Подробности доступны в журнале запусков.',
    partial_success: 'ETL выполнен частично. Подробности доступны в журнале запусков.',
};

interface History {
    date: string;
    data: DashboardCurveData | null;
    error?: string;
}

export default function Dashboard({ visible }: { visible: boolean }) {
    const [selectedDate, setSelectedDate] = useState(getMoscowDate);
    const [history, setHistory] = useState<History | null>(null);
    const [revision, setRevision] = useState(0);
    const [running, setRunning] = useState(false);
    const [etlStatus, setEtlStatus] = useState<{ message: string; id?: string } | null>(null);
    const [activeScenarios, setActiveScenarios] = useState<string[]>([]);
    const [showBase, setShowBase] = useState(true);
    const [chartType, setChartType] = useState<'step' | 'scatter'>('step');

    useEffect(() => {
        if (!visible) return;
        const controller = new AbortController();
        fetchProcessedCurveByDate(selectedDate, controller.signal).then(
            (data) => {
                if (!controller.signal.aborted) setHistory({ date: selectedDate, data });
            },
            (error: Error) => {
                if (!controller.signal.aborted) {
                    setHistory({ date: selectedDate, data: null, error: error.message });
                }
            }
        );
        return () => controller.abort();
    }, [selectedDate, revision, visible]);

    function changeDate(date: string) {
        if (date === selectedDate) return;
        setEtlStatus(null);
        setHistory(null);
        setSelectedDate(date);
    }

    async function runEtl() {
        setRunning(true);
        setEtlStatus(null);
        try {
            const run = await startEtl(selectedDate);
            setEtlStatus({ message: etlMessages[run.status], id: run.etl_run_id });
            setHistory(null);
            setRevision((value) => value + 1);
        } catch (error) {
            setEtlStatus({ message: error instanceof Error ? error.message : 'Ошибка запуска ETL' });
        } finally {
            setRunning(false);
        }
    }

    if (!visible) return null;

    const loading = history?.date !== selectedDate;
    const data = loading ? null : history.data;
    const selectedScenarios = data?.scenarios.filter(({ id }) => activeScenarios.includes(id)) ?? [];

    return (
        <div className="dashboard">
            <div className="dashboard-header">
                <div>
                    <h2 className="dashboard-title">
                        <BarChart3 className="dashboard-title-icon" aria-hidden="true" />
                        Дашборд IRRBB
                    </h2>
                    {data && <p className="dashboard-subtitle">Котировка в {data.quoteTime} · {data.points.length} сроков</p>}
                </div>
                {data && (
                    <div className="dashboard-controls">
                        <button
                            type="button"
                            onClick={() => setChartType('step')}
                            className={`chart-type-btn ${chartType === 'step' ? 'active' : ''}`}
                            aria-label="Ступенчатый график"
                            aria-pressed={chartType === 'step'}
                        >
                            <BarChart3 className="chart-type-btn-icon" />
                        </button>
                        <button
                            type="button"
                            onClick={() => setChartType('scatter')}
                            className={`chart-type-btn ${chartType === 'scatter' ? 'active' : ''}`}
                            aria-label="Точечный график"
                            aria-pressed={chartType === 'scatter'}
                        >
                            <LineChartIcon className="chart-type-btn-icon" />
                        </button>
                    </div>
                )}
            </div>

            <div className="controls-grid">
                <section className="date-selector">
                    <DateSelector date={selectedDate} onChange={changeDate} disabled={running} />
                    <button type="button" className="etl-button" disabled={running} onClick={runEtl}>
                        <Play aria-hidden="true" size={16} />
                        {running ? 'ETL выполняется…' : 'Запустить ETL'}
                    </button>
                    <div className="etl-result" role="status">
                        {etlStatus?.message}
                        {etlStatus?.id && <small>ID запуска {etlStatus.id}</small>}
                    </div>
                </section>
                {data && (
                    <ScenarioSelector
                        scenarios={data.scenarios}
                        activeScenarios={activeScenarios}
                        onToggle={(id) => setActiveScenarios((previous) => (
                            previous.includes(id)
                                ? previous.filter((active) => active !== id)
                                : [...previous, id]
                        ))}
                        onClearAll={() => setActiveScenarios([])}
                        onSelectAll={() => setActiveScenarios(data.scenarios.map(({ id }) => id))}
                    />
                )}
            </div>

            <CurveExport key={selectedDate} date={selectedDate} revision={revision} disabled={running} />

            <section className="chart-card">
                {!data ? (
                    <p className="chart-status" role={history?.error ? 'alert' : 'status'}>
                        {loading ? 'Загрузка кривых…' : history.error ?? 'Нет данных за выбранную дату'}
                    </p>
                ) : (
                    <>
                        <div className="chart-card-header">
                            <h3 className="chart-card-title">Кривая доходности</h3>
                            <label className="chart-checkbox">
                                <input
                                    type="checkbox"
                                    checked={showBase}
                                    onChange={(event) => setShowBase(event.target.checked)}
                                    className="chart-checkbox-input"
                                />
                                <span className="chart-checkbox-label">Базовая кривая</span>
                            </label>
                        </div>
                        <div className="chart-container">
                            <YieldCurveChart
                                points={data.points}
                                scenarios={selectedScenarios}
                                showBase={showBase}
                                chartType={chartType}
                            />
                        </div>
                    </>
                )}
            </section>

            {data && (
                <section className="bucket-table-card">
                    <h3 className="bucket-table-title">Ставки по срокам</h3>
                    <table className="bucket-table">
                        <thead>
                        <tr>
                            <th scope="col">Срок, лет</th>
                            <th scope="col" className="right">Базовая ставка, %</th>
                            {selectedScenarios.map((scenario) => (
                                <th scope="col" key={scenario.id} className="right" style={{ color: scenario.color }}>
                                    {scenario.name}, %
                                </th>
                            ))}
                        </tr>
                        </thead>
                        <tbody>
                        {data.points.map((point) => (
                            <tr key={point.tenor}>
                                <td className="mono white">{formatTenor(point.tenor)}</td>
                                <td className="right mono white">{formatRate(point.baseline)}</td>
                                {selectedScenarios.map(({ id }) => {
                                    const rate = point.rates[id];
                                    return <td key={id} className="right mono">{rate === undefined ? '—' : formatRate(rate)}</td>;
                                })}
                            </tr>
                        ))}
                        </tbody>
                    </table>
                </section>
            )}
        </div>
    );
}
