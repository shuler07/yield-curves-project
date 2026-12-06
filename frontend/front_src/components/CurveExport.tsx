import { useEffect, useState } from 'react';
import DateSelector from './DateSelector';
import { downloadCurve, exportCurveOptions, fetchCurveAvailability, type CurveAvailability } from './yieldCurveApi';

interface CurveExportProps {
    date: string;
    revision: number;
    disabled: boolean;
}

interface AvailabilityResult {
    key: string;
    dates?: CurveAvailability;
    error?: string;
}

const dayMilliseconds = 86_400_000;
const displayDate = new Intl.DateTimeFormat('ru-RU', { timeZone: 'UTC' });

function monthEnd(month: string): string {
    const [year, number] = month.split('-').map(Number);
    return new Date(Date.UTC(year, number, 0)).toISOString().slice(0, 10);
}

function eligibleDates(data: CurveAvailability | undefined, selected: string[]): Set<string> {
    if (!data || selected.length === 0) return new Set();
    if (!selected.includes('raw')) return new Set(data.processed_dates);
    if (selected.length === 1) return new Set(data.raw_dates);
    const processed = new Set(data.processed_dates);
    return new Set(data.raw_dates.filter((day) => processed.has(day)));
}

function firstGap(from: string, to: string, dates: Set<string>): string | undefined {
    const last = Date.parse(to);
    for (let time = Date.parse(from); time <= last; time += dayMilliseconds) {
        const day = new Date(time);
        const weekday = day.getUTCDay();
        if (weekday !== 0 && weekday !== 6 && !dates.has(day.toISOString().slice(0, 10))) {
            return displayDate.format(day);
        }
    }
}

export default function CurveExport({ date, revision, disabled }: CurveExportProps) {
    const [from, setFrom] = useState(date);
    const [to, setTo] = useState(date);
    const [selected, setSelected] = useState(['Baseline']);
    const [availability, setAvailability] = useState<AvailabilityResult>();
    const [downloading, setDownloading] = useState(false);
    const [error, setError] = useState('');

    const firstMonth = (from < to ? from : to).slice(0, 7);
    const lastMonth = (from < to ? to : from).slice(0, 7);
    const lookupStart = `${firstMonth}-01`;
    const lookupEnd = monthEnd(lastMonth);
    const key = `${lookupStart}/${lookupEnd}/${revision}`;
    const coverage = availability?.key === key ? availability : undefined;

    useEffect(() => {
        const controller = new AbortController();
        fetchCurveAvailability(lookupStart, lookupEnd, controller.signal).then(
            (dates) => {
                if (!controller.signal.aborted) setAvailability({ key, dates });
            },
            (failure: Error) => {
                if (!controller.signal.aborted) setAvailability({ key, error: failure.message });
            },
        );
        return () => controller.abort();
    }, [key, lookupStart, lookupEnd]);

    const green = eligibleDates(coverage?.dates, selected);
    const ordered = from <= to;
    const gap = coverage?.dates && ordered && selected.length > 0 ? firstGap(from, to, green) : undefined;
    const hasData = [...green].some((day) => day >= from && day <= to);
    const locked = disabled || downloading;
    const canDownload = !locked && ordered && hasData && !gap;
    const allSelected = selected.length === exportCurveOptions.length;

    function toggleCurve(id: string) {
        setError('');
        setSelected((previous) => previous.includes(id)
            ? previous.filter((name) => name !== id)
            : [...previous, id]);
    }

    async function save(format: 'csv' | 'xlsx') {
        setDownloading(true);
        setError('');
        try {
            await downloadCurve(from, to, selected, format);
        } catch (failure) {
            setError(failure instanceof Error ? failure.message : 'Не удалось скачать кривые');
        } finally {
            setDownloading(false);
        }
    }

    return (
        <section className="curve-export" aria-labelledby="export-title">
            <h3 id="export-title">Выгрузка кривых</h3>
            <div className="curve-export-controls">
                <div className="curve-export-calendars">
                    <DateSelector label="С" date={from} availableDates={green} disabled={locked}
                        onChange={(value) => { setFrom(value); setError(''); }} />
                    <DateSelector label="По" date={to} availableDates={green} disabled={locked}
                        onChange={(value) => { setTo(value); setError(''); }} />
                </div>

                <fieldset className="curve-export-types" disabled={locked}>
                    <legend>Кривые для выгрузки</legend>
                    <button type="button" onClick={() => {
                        setSelected(allSelected ? [] : exportCurveOptions.map(({ id }) => id));
                        setError('');
                    }}>
                        {allSelected ? 'Снять все' : 'Выбрать все'}
                    </button>
                    <div className="curve-export-options">
                        {exportCurveOptions.map(({ id, label }) => (
                            <label key={id}>
                                <input type="checkbox" checked={selected.includes(id)}
                                    onChange={() => toggleCurve(id)} />
                                {label}
                            </label>
                        ))}
                    </div>
                </fieldset>
            </div>

            <p className="curve-export-legend">
                <span aria-hidden="true" /> Есть данные по всем выбранным кривым
            </p>
            <div className="curve-export-buttons">
                <button type="button" disabled={!canDownload} onClick={() => save('csv')}>
                    Скачать CSV
                </button>
                <button type="button" disabled={!canDownload} onClick={() => save('xlsx')}>
                    Скачать Excel
                </button>
            </div>
            {!ordered && <p role="status">Начальная дата позже конечной.</p>}
            {ordered && selected.length === 0 && <p role="status">Выберите хотя бы одну кривую.</p>}
            {!coverage && <p role="status">Проверка дат…</p>}
            {coverage?.error && <p role="alert">{coverage.error}</p>}
            {gap && <p role="status">Нет полного набора выбранных кривых за {gap}.</p>}
            {coverage?.dates && ordered && selected.length > 0 && !gap && !hasData && (
                <p role="status">Нет данных для выгрузки за выбранный период.</p>
            )}
            {downloading && <p role="status">Подготовка файла…</p>}
            {error && <p role="alert">{error}</p>}
        </section>
    );
}
