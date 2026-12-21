import { useState, type FormEvent } from 'react';
import { getMoscowDate } from './DateSelector';
import SeriesChart, { bucketSeries, formatScenarioRate } from './SeriesChart';
import {
    calculateScenario, maxBuckets, maxTenor, saveScenario,
    type Bucket, type BucketResult, type ScenarioRevision,
} from './scenarioApi';
import { formatTenor } from './yieldCurveApi';

export interface EditorSeed {
    scenario: ScenarioRevision;
    copy: boolean;
}

interface BucketRow extends Bucket {
    key: number;
}

const columns: { key: keyof Bucket; title: string }[] = [
    { key: 'lower_years', title: 'От, лет' },
    { key: 'upper_years', title: 'До, лет' },
    { key: 'absolute_rate_pct', title: 'Ставка, %' },
    { key: 'shock_bps', title: 'Сдвиг, б.п.' },
];

export function BucketTable({ buckets }: { buckets: Bucket[] | BucketResult[] }) {
    const showResult = buckets.some((bucket) => 'discount_factor' in bucket);
    return (
        <div className="workspace-table-scroll">
            <table className="workspace-table">
                <thead><tr>
                    <th scope="col">От, лет</th>
                    <th scope="col">До, лет</th>
                    <th scope="col">Ставка, %</th>
                    <th scope="col">Сдвиг, б.п.</th>
                    {showResult && <th scope="col">Стресс-ставка, %</th>}
                    {showResult && <th scope="col">Коэффициент дисконтирования</th>}
                </tr></thead>
                <tbody>
                    {buckets.map((bucket) => (
                        <tr key={bucket.lower_years}>
                            <td>{formatTenor(Number(bucket.lower_years))}</td>
                            <td>{formatTenor(Number(bucket.upper_years))}</td>
                            <td>{formatScenarioRate(bucket.absolute_rate_pct)}</td>
                            <td>{formatScenarioRate(bucket.shock_bps)}</td>
                            {showResult && <td>{'stressed_rate_pct' in bucket
                                ? formatScenarioRate(String(bucket.stressed_rate_pct)) : '—'}</td>}
                            {showResult && <td>{'discount_factor' in bucket
                                ? <span className="discount-factor">{String(bucket.discount_factor)}</span> : '—'}</td>}
                        </tr>
                    ))}
                </tbody>
            </table>
        </div>
    );
}

function validate(rows: BucketRow[]): string | null {
    if (!rows.length) return 'Добавьте хотя бы один бакет.';
    if (rows.length > maxBuckets) return `В сетке должно быть не больше ${maxBuckets} бакетов.`;
    const intervals = [];
    for (const [index, row] of rows.entries()) {
        const values = columns.map(({ key }) => row[key]);
        if (values.some((value) => !value.trim() || !Number.isFinite(Number(value)))) {
            return `Заполните все поля бакета ${index + 1} числами.`;
        }
        const start = Number(row.lower_years);
        const end = Number(row.upper_years);
        if (start < 0 || start >= end || end > maxTenor) {
            return `Проверьте границы бакета ${index + 1}. Начало от 0, конец больше начала и не больше ${maxTenor}.`;
        }
        const rate = Number(row.absolute_rate_pct);
        const shock = Number(row.shock_bps);
        if (rate < -99 || rate > 100) return `Ставка бакета ${index + 1} должна быть от −99% до 100%.`;
        if (Math.abs(shock) > 10000) return `Сдвиг бакета ${index + 1} должен быть от −10 000 до 10 000 б.п.`;
        intervals.push({ start, end, number: index + 1 });
    }
    intervals.sort((first, second) => first.start - second.start);
    if (intervals[0].start !== 0) return 'Первый бакет должен начинаться с нуля лет.';
    for (let index = 1; index < intervals.length; index += 1) {
        if (intervals[index - 1].end > intervals[index].start) {
            return `Бакеты ${intervals[index - 1].number} и ${intervals[index].number} пересекаются.`;
        }
        if (intervals[index - 1].end < intervals[index].start) {
            return `Между бакетами ${intervals[index - 1].number} и ${intervals[index].number} есть разрыв.`;
        }
    }
    return null;
}

export default function ScenarioEditor({ seed }: { seed?: EditorSeed }) {
    const initialBuckets = seed?.scenario.buckets
        ?? [{ lower_years: '0', upper_years: '1', absolute_rate_pct: '', shock_bps: '0' }];
    const [rows, setRows] = useState<BucketRow[]>(() => initialBuckets.map((bucket, key) => ({ ...bucket, key })));
    const [nextKey, setNextKey] = useState(initialBuckets.length);
    const [name, setName] = useState(() => {
        if (!seed) return '';
        return seed.copy ? `${seed.scenario.name.slice(0, 112)} (копия)` : seed.scenario.name;
    });
    const [description, setDescription] = useState(seed?.scenario.description ?? '');
    const [date, setDate] = useState(seed?.scenario.curve_date ?? getMoscowDate);
    const [saved, setSaved] = useState(seed?.copy ? undefined : seed?.scenario);
    const [result, setResult] = useState<BucketResult[] | null>(null);
    const [pending, setPending] = useState(false);
    const [error, setError] = useState('');
    const [message, setMessage] = useState('');

    function changeRows(next: BucketRow[]) {
        setRows(next);
        setResult(null);
        setError('');
        setMessage('');
    }

    function addRow() {
        const end = rows.reduce((largest, row) => Math.max(largest, Number(row.upper_years)), 0);
        changeRows([...rows, {
            key: nextKey, lower_years: String(end), upper_years: '', absolute_rate_pct: '', shock_bps: '0',
        }]);
        setNextKey(nextKey + 1);
    }

    async function run(action: 'calculate' | 'save') {
        setError('');
        setMessage('');
        const problem = validate(rows);
        if (problem) {
            setError(problem);
            return;
        }
        if (action === 'save' && (!name.trim() || !date)) {
            setError('Укажите название и дату кривой.');
            return;
        }
        const buckets = rows.map(({ lower_years, upper_years, absolute_rate_pct, shock_bps }) => (
            { lower_years, upper_years, absolute_rate_pct, shock_bps }
        ));
        setPending(true);
        try {
            if (action === 'calculate') {
                setResult((await calculateScenario(buckets)).points);
            } else {
                const revision = await saveScenario({
                    name, description: description.trim() || null, curve_date: date, buckets,
                }, saved);
                setSaved(revision);
                setName(revision.name);
                setMessage(`Сценарий «${revision.name}» сохранён, версия ${revision.version}.`);
            }
        } catch (failure) {
            setError(failure instanceof Error ? failure.message : 'Операция завершилась ошибкой.');
        } finally {
            setPending(false);
        }
    }

    function submit(event: FormEvent) {
        event.preventDefault();
        void run('calculate');
    }

    const segments = result?.map((bucket) => ({
        start: Number(bucket.lower_years), end: Number(bucket.upper_years),
        base: Number(bucket.absolute_rate_pct), stress: Number(bucket.stressed_rate_pct),
    }));

    return (
        <div className="workspace">
            <header><h2>Конструктор стрессовых сценариев</h2></header>
            <form className="workspace-card" onSubmit={submit} noValidate aria-busy={pending}>
                <div className="workspace-fields">
                    <label>Название сценария
                        <input value={name} onChange={(event) => { setName(event.target.value); setMessage(''); }}
                            maxLength={120} disabled={pending} />
                    </label>
                    <label>Дата кривой
                        <input type="date" value={date} onChange={(event) => { setDate(event.target.value); setMessage(''); }}
                            disabled={pending} />
                    </label>
                    {saved && <span className="workspace-muted">Сохранённая версия {saved.version}</span>}
                </div>
                <div className="workspace-fields">
                    <label>Описание
                        <input value={description} maxLength={2000} disabled={pending}
                            onChange={(event) => { setDescription(event.target.value); setMessage(''); }} />
                    </label>
                </div>
                <div className="workspace-card-heading">
                    <h3>Временные бакеты</h3>
                    <button type="button" className="workspace-button" onClick={addRow}
                        disabled={pending || rows.length >= maxBuckets}>Добавить бакет</button>
                </div>
                <p className="workspace-muted">Сетка начинается с нуля и идёт без разрывов. Конечная граница входит в последний бакет. Максимальный срок 100 лет. Сдвиг +100 б.п. прибавляет к ставке 1 п.п.</p>
                <div className="workspace-table-scroll">
                    <table className="workspace-table workspace-grid">
                        <thead><tr>
                            <th scope="col">Бакет</th>
                            {columns.map(({ key, title }) => <th scope="col" key={key}>{title}</th>)}
                            <th scope="col">Действие</th>
                        </tr></thead>
                        <tbody>
                            {rows.map((row, index) => (
                                <tr key={row.key}>
                                    <th scope="row">{index + 1}</th>
                                    {columns.map(({ key, title }) => (
                                        <td key={key}><input type="number" step="any" value={row[key]} disabled={pending}
                                            aria-label={`Бакет ${index + 1} — ${title}`}
                                            onChange={(event) => changeRows(rows.map((item) => item.key === row.key
                                                ? { ...item, [key]: event.target.value } : item))}
                                        /></td>
                                    ))}
                                    <td><button type="button" className="workspace-button"
                                        aria-label={`Удалить бакет ${index + 1}`} disabled={pending}
                                        onClick={() => changeRows(rows.filter((item) => item.key !== row.key))}>
                                        Удалить
                                    </button></td>
                                </tr>
                            ))}
                        </tbody>
                    </table>
                </div>
                <div className="workspace-actions">
                    <button type="submit" className="workspace-button primary" disabled={pending}>Рассчитать</button>
                    <button type="button" className="workspace-button" onClick={() => void run('save')} disabled={pending}>
                        {saved ? 'Сохранить новую версию' : 'Сохранить сценарий'}
                    </button>
                    {pending && <span role="status">Выполняется запрос…</span>}
                </div>
                {error && <p className="workspace-error" role="alert">{error}</p>}
                {message && <p role="status">{message}</p>}
            </form>
            {result && segments && (
                <section className="workspace-card">
                    <h3>Результат расчёта</h3>
                    <SeriesChart series={[
                        { id: 'base', label: 'Заданная ставка', color: '#93c5fd', bucketed: true,
                            points: bucketSeries(segments.map(({ start, end, base }) => ({ start, end, rate: base }))) },
                        { id: 'stress', label: 'Стресс-ставка', color: '#fb923c', bucketed: true,
                            points: bucketSeries(segments.map(({ start, end, stress }) => ({ start, end, rate: stress }))) },
                    ]} />
                    <BucketTable buckets={result} />
                </section>
            )}
        </div>
    );
}
