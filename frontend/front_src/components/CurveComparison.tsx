import { useState, type FormEvent } from 'react';
import { getMoscowDate } from './DateSelector';
import SeriesChart, { bucketSeries, type ChartSeries } from './SeriesChart';
import { calculateSavedCurve, maxTenor, type BucketResult } from './scenarioApi';
import { useScenarioCatalog, useScenarioVersions } from './useScenarioCatalog';
import { exportCurveOptions, fetchProcessedSnapshot, saveDownload, type ProcessedSnapshot } from './yieldCurveApi';

type Curve = {
    id: string;
    label: string;
    name: string;
    date: string;
    color: string;
} & (
    { kind: 'standard'; quoteTime: string; version: string | null; points: ProcessedSnapshot['curves'][number]['points'] }
    | { kind: 'custom'; scenarioId: string; version: number; quoteTime: string; buckets: BucketResult[] }
);

type NewCurve = Omit<Extract<Curve, { kind: 'standard' }>, 'color'>
    | Omit<Extract<Curve, { kind: 'custom' }>, 'color'>;

const colors = ['#93c5fd', '#fb923c', '#34d399', '#e879f9', '#facc15', '#22d3ee', '#f87171', '#c4b5fd'];
const standardOptions = exportCurveOptions.filter(({ id }) => id !== 'raw');
const csvText = (value: string) => {
    const safe = /^[\s\uFEFF]*(?:[=+@-]|[\t\r\n])/.test(value) ? `'${value}` : value;
    return `"${safe.replace(/"/g, '""')}"`;
};

function filterCurve(curve: Curve, min: number, max: number) {
    const series: ChartSeries = { id: curve.id, label: curve.label, color: curve.color, points: [] };
    const rows: (string | number)[][] = [];
    if (curve.kind === 'standard') {
        const fields = [curve.date, curve.quoteTime, 'standard', csvText(curve.name), '', csvText(curve.version ?? '')];
        for (const point of curve.points) {
            const tenor = Number(point.tenor);
            if (tenor < min || tenor > max) continue;
            const rate = Number(point.yield_rate) * 100;
            series.points.push({ tenor, rate });
            rows.push([...fields, point.tenor, '', '', rate.toFixed(8), point.discount_factor]);
        }
    } else {
        const fields = [curve.date, curve.quoteTime, 'custom', csvText(curve.name), curve.scenarioId, curve.version];
        const segments = [];
        for (const bucket of curve.buckets) {
            const start = Math.max(min, Number(bucket.lower_years));
            const end = Math.min(max, Number(bucket.upper_years));
            if (start >= end) continue;
            segments.push({ start, end, rate: Number(bucket.stressed_rate_pct) });
            rows.push([...fields, bucket.tenor_years, start, end, bucket.stressed_rate_pct, bucket.discount_factor]);
        }
        series.points = bucketSeries(segments);
        series.bucketed = true;
    }
    return { series, rows };
}

export default function CurveComparison() {
    const [date, setDate] = useState(getMoscowDate);
    const [code, setCode] = useState('Baseline');
    const [scenarioId, setScenarioId] = useState('');
    const [version, setVersion] = useState<number>();
    const [customDate, setCustomDate] = useState('');
    const [curves, setCurves] = useState<Curve[]>([]);
    const [hidden, setHidden] = useState<string[]>([]);
    const [minimum, setMinimum] = useState('');
    const [maximum, setMaximum] = useState('');
    const [pending, setPending] = useState(false);
    const [error, setError] = useState('');
    const catalog = useScenarioCatalog();
    const versions = useScenarioVersions(scenarioId);
    const revisions = versions && 'data' in versions ? versions.data : [];
    const selected = revisions.find((item) => item.version === version) ?? revisions[0];
    const min = minimum === '' ? 0 : Number(minimum);
    const max = maximum === '' ? Infinity : Number(maximum);
    const validFilter = min >= 0 && min < max && min <= maxTenor && (max <= maxTenor || maximum === '');
    const filtered = validFilter
        ? curves.filter(({ id }) => !hidden.includes(id)).map((curve) => filterCurve(curve, min, max))
        : [];
    const visible = filtered.filter(({ rows }) => rows.length > 0);

    function addCurve(curve: NewCurve) {
        if (curves.some(({ id }) => id === curve.id)) {
            setHidden((previous) => previous.filter((id) => id !== curve.id));
            return;
        }
        const color = colors.find((item) => !curves.some((existing) => existing.color === item))
            ?? colors[curves.length % colors.length];
        setCurves((previous) => [...previous, { ...curve, color }]);
    }

    async function addStandard(event: FormEvent) {
        event.preventDefault();
        setError('');
        setPending(true);
        try {
            const snapshot = await fetchProcessedSnapshot(date);
            const curve = snapshot?.curves.find(({ scenario }) => scenario === code);
            if (!snapshot || !curve) {
                setError(`За ${date} нет сохранённой кривой этого типа.`);
                return;
            }
            const title = standardOptions.find(({ id }) => id === code)?.label ?? code;
            const versionLabel = curve.scenario_version ? ` · ${curve.scenario_version}` : '';
            addCurve({
                id: `standard:${date}:${snapshot.quote_time}:${code}:${curve.scenario_version ?? ''}`,
                kind: 'standard', name: code, label: `${title} · ${date}${versionLabel}`,
                date, quoteTime: snapshot.quote_time, version: curve.scenario_version, points: curve.points,
            });
        } catch (failure) {
            setError(failure instanceof Error ? failure.message : 'Не удалось загрузить кривую.');
        } finally {
            setPending(false);
        }
    }

    async function addCustom(event: FormEvent) {
        event.preventDefault();
        if (!selected) return;
        setError('');
        setPending(true);
        try {
            const result = await calculateSavedCurve(selected, customDate || selected.curve_date);
            addCurve({
                id: `custom:${selected.scenario_id}:${selected.version}:${result.curve_date}`,
                kind: 'custom', name: selected.name, scenarioId: selected.scenario_id,
                label: `${selected.name} · ${result.curve_date} · вер. ${selected.version}`,
                date: result.curve_date, quoteTime: result.quote_time, version: selected.version, buckets: result.points,
            });
        } catch (failure) {
            setError(failure instanceof Error ? failure.message : 'Не удалось загрузить сценарий.');
        } finally {
            setPending(false);
        }
    }

    function exportSelection() {
        const header = 'curve_date;quote_time;curve_type;scenario;scenario_id;scenario_version;tenor_years;start_years;end_years;yield_rate_pct;discount_factor';
        const lines = visible.flatMap(({ rows }) => rows.map((row) => row.join(';')));
        saveDownload(new Blob(['\uFEFF', [header, ...lines].join('\r\n'), '\r\n'], {
            type: 'text/csv;charset=utf-8',
        }), 'curve-comparison.csv');
    }

    return (
        <div className="workspace">
            <header><h2>Сравнение кривых доходности</h2></header>
            <div className="workspace-two-columns">
                <form className="workspace-card" onSubmit={(event) => void addStandard(event)}>
                    <h3>Стандартная кривая</h3>
                    <div className="workspace-fields">
                        <label>Дата котировки
                            <input type="date" min="2014-01-01" max={getMoscowDate()} required
                                disabled={pending} value={date} onChange={(event) => setDate(event.target.value)} />
                        </label>
                        <label>Тип кривой
                            <select value={code} disabled={pending} onChange={(event) => setCode(event.target.value)}>
                                {standardOptions.map(({ id, label }) => <option key={id} value={id}>{label}</option>)}
                            </select>
                        </label>
                    </div>
                    <button className="workspace-button" type="submit" disabled={pending}>Добавить стандартную кривую</button>
                </form>
                <form className="workspace-card" onSubmit={(event) => void addCustom(event)}>
                    <h3>Пользовательская кривая</h3>
                    <div className="workspace-fields">
                        <label>Сценарий
                            <select value={scenarioId} disabled={pending || !catalog || 'error' in catalog}
                                onChange={(event) => { setScenarioId(event.target.value); setVersion(undefined); setCustomDate(''); }}>
                                <option value="">{catalog ? 'Выберите сценарий' : 'Загрузка…'}</option>
                                {catalog && 'data' in catalog && catalog.data.map((scenario) => (
                                    <option key={scenario.scenario_id} value={scenario.scenario_id}>
                                        {scenario.name} · {scenario.curve_date}{scenario.is_active ? '' : ' (архив)'}
                                    </option>
                                ))}
                            </select>
                        </label>
                        <label>Версия
                            <select disabled={pending || !selected} value={selected?.version ?? ''}
                                onChange={(event) => { setVersion(Number(event.target.value)); setCustomDate(''); }}>
                                {!selected && <option value="">—</option>}
                                {revisions.map((revision) => (
                                    <option key={revision.version} value={revision.version}>
                                        {revision.version} · {revision.curve_date}
                                    </option>
                                ))}
                            </select>
                        </label>
                        <label>Дата расчёта
                            <input type="date" disabled={pending || !selected} required
                                value={customDate || selected?.curve_date || ''}
                                onChange={(event) => setCustomDate(event.target.value)} />
                        </label>
                    </div>
                    {catalog && 'error' in catalog && <p className="workspace-error" role="alert">{catalog.error}</p>}
                    {catalog && 'data' in catalog && catalog.data.length === 0 && <p>Пока нет сохранённых сценариев.</p>}
                    {versions && 'error' in versions && <p className="workspace-error" role="alert">{versions.error}</p>}
                    <button className="workspace-button" type="submit" disabled={pending || !selected}>
                        Добавить пользовательскую кривую
                    </button>
                </form>
            </div>
            {error && <p className="workspace-error" role="alert">{error}</p>}
            {pending && <p role="status">Загрузка кривой…</p>}
            <section className="workspace-card">
                <div className="workspace-card-heading">
                    <h3>Кривые на графике</h3>
                    <button className="workspace-button primary" type="button" disabled={!visible.length}
                        onClick={exportSelection}>Скачать выбранные кривые (CSV)</button>
                </div>
                <div className="workspace-fields">
                    <label>Срок от, лет
                        <input type="number" step="any" min={0} max={maxTenor} value={minimum}
                            onChange={(event) => setMinimum(event.target.value)} />
                    </label>
                    <label>Срок до, лет
                        <input type="number" step="any" min={0} max={maxTenor} value={maximum}
                            onChange={(event) => setMaximum(event.target.value)} />
                    </label>
                    <button type="button" className="workspace-button" disabled={!minimum && !maximum}
                        onClick={() => { setMinimum(''); setMaximum(''); }}>Сбросить фильтр</button>
                </div>
                {curves.length > 0 && <ul className="comparison-list">
                    {curves.map((curve) => (
                        <li key={curve.id}>
                            <label>
                                <input type="checkbox" checked={!hidden.includes(curve.id)} onChange={(event) => {
                                    const checked = event.target.checked;
                                    setHidden((previous) => checked
                                        ? previous.filter((id) => id !== curve.id) : [...previous, curve.id]);
                                }} />
                                <span style={{ color: curve.color }}>{curve.label}</span>
                            </label>
                            <button type="button" className="workspace-button" aria-label={`Убрать ${curve.label}`}
                                onClick={() => {
                                    setCurves((previous) => previous.filter(({ id }) => id !== curve.id));
                                    setHidden((previous) => previous.filter((id) => id !== curve.id));
                                }}>Убрать</button>
                        </li>
                    ))}
                </ul>}
                {!validFilter ? <p className="workspace-error" role="alert">Укажите допустимый диапазон сроков. Конец должен быть больше начала.</p>
                    : visible.length > 0 ? <SeriesChart series={visible.map(({ series }) => series)} />
                    : <p className="workspace-muted">{curves.length
                        ? 'В выбранном диапазоне нет точек отмеченных кривых.'
                        : 'Добавьте кривые для сравнения.'}</p>}
            </section>
        </div>
    );
}
