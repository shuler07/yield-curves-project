export interface StressScenario {
    id: string;
    name: string;
    nameRu: string;
    color: string;
}

export interface CurvePoint {
    tenor: number;
    baseline: number;
    rates: Partial<Record<string, number>>;
}

export interface DashboardCurveData {
    quoteTime: string;
    points: CurvePoint[];
    scenarios: StressScenario[];
}

interface ProcessedPoint {
    tenor: string;
    yield_rate: string;
    discount_factor: string;
}

export interface ProcessedSnapshot {
    quote_time: string;
    curves: { scenario: string; scenario_version: string | null; points: ProcessedPoint[] }[];
}

export interface EtlRun {
    etl_run_id: string;
    status: 'success' | 'no_data' | 'failed' | 'partial_success';
    snapshot_count: number;
    rows_saved: number;
}

export interface EtlRunEntry {
    id: string;
    run_type: 'manual' | 'scheduled';
    date_from: string;
    date_to: string;
    started_at: string;
    finished_at: string | null;
    status: EtlRun['status'] | 'running' | 'skipped_calendar';
    rows_processed: number;
    rows_saved: number;
    reason: string | null;
    error: string | null;
}

export const etlStatusLabels: Record<EtlRunEntry['status'], string> = {
    running: 'Выполняется',
    success: 'Завершён',
    partial_success: 'Завершён частично',
    failed: 'Ошибка',
    skipped_calendar: 'Пропущен по календарю',
    no_data: 'Нет данных',
};

const scenarioMeta: Record<string, Omit<StressScenario, 'id'>> = {
    Parallel_Up: { name: 'Parallel Up', nameRu: 'Параллельный сдвиг вверх', color: '#ef4444' },
    Parallel_Down: { name: 'Parallel Down', nameRu: 'Параллельный сдвиг вниз', color: '#3b82f6' },
    Short_Up: { name: 'Short Up', nameRu: 'Рост коротких ставок', color: '#a855f7' },
    Short_Down: { name: 'Short Down', nameRu: 'Снижение коротких ставок', color: '#06b6d4' },
    Steepener: { name: 'Steepener', nameRu: 'Увеличение крутизны', color: '#f59e0b' },
    Flattener: { name: 'Flattener', nameRu: 'Уплощение кривой', color: '#10b981' },
};

export const exportCurveOptions = [
    { id: 'raw', label: 'Исходная кривая Мосбиржи' },
    { id: 'Baseline', label: 'Базовая кривая' },
    ...Object.entries(scenarioMeta).map(([id, scenario]) => ({ id, label: scenario.nameRu })),
];

export interface CurveAvailability {
    raw_dates: string[];
    processed_dates: string[];
}

const tenorFormat = new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 6 });
const rateFormat = new Intl.NumberFormat('ru-RU', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
});

export function formatTenor(tenor: number): string {
    if (tenor === 0.002740) return '1 день';
    if (tenor === 0.083333) return '1 мес.';
    return tenorFormat.format(tenor);
}

export function formatRate(rate: number): string {
    return rateFormat.format(rate);
}

async function fetchApi(path: string, init?: RequestInit): Promise<Response> {
    const response = await fetch(`/api${path}`, init);
    if (!response.ok) {
        const body = await response.json().catch(() => null);
        if (typeof body?.detail === 'string') throw new Error(body.detail);
        const issue = Array.isArray(body?.detail) ? body.detail[0] : undefined;
        if (issue?.type === 'value_error' && typeof issue.ctx?.error === 'string' && issue.ctx.error) {
            throw new Error(issue.ctx.error);
        }
        if (typeof issue?.msg === 'string' && issue.msg.startsWith('Value error, ')) {
            throw new Error(issue.msg.slice('Value error, '.length));
        }
        if (typeof issue?.type === 'string' && issue.type.startsWith('decimal_')) {
            const index = issue.loc?.[2];
            const prefix = typeof index === 'number' ? `Бакет ${index + 1}` : 'Параметры бакета';
            throw new Error(`${prefix} · число должно содержать до 6 знаков после запятой и допустимую целую часть.`);
        }
        throw new Error(`Ошибка API (HTTP ${response.status})`);
    }
    return response;
}

export async function fetchJson<T>(path: string, init?: RequestInit): Promise<T> {
    return (await fetchApi(path, init)).json() as Promise<T>;
}

export async function fetchProcessedSnapshot(
    date: string,
    signal?: AbortSignal
): Promise<ProcessedSnapshot | undefined> {
    const query = new URLSearchParams({ date, load_missing: 'false' });
    const { snapshots } = await fetchJson<{ snapshots: ProcessedSnapshot[] }>(
        `/curves/processed?${query}`, { signal }
    );
    // The API orders snapshots by quote time. Display the latest one for the date.
    return snapshots[snapshots.length - 1];
}

export async function fetchProcessedCurveByDate(
    date: string,
    signal: AbortSignal
): Promise<DashboardCurveData | null> {
    const snapshot = await fetchProcessedSnapshot(date, signal);
    if (!snapshot) return null;

    const baseline = snapshot.curves.find((curve) => curve.scenario === 'Baseline');
    if (!baseline) throw new Error('В ответе API отсутствует базовая кривая');

    const points = new Map<number, CurvePoint>();
    for (const point of baseline.points) {
        const tenor = Number(point.tenor);
        points.set(tenor, { tenor, baseline: Number(point.yield_rate) * 100, rates: {} });
    }

    const stressCurves = snapshot.curves.filter((curve) => curve.scenario !== 'Baseline');
    for (const curve of stressCurves) {
        for (const point of curve.points) {
            const baselinePoint = points.get(Number(point.tenor));
            if (baselinePoint) baselinePoint.rates[curve.scenario] = Number(point.yield_rate) * 100;
        }
    }

    return {
        quoteTime: snapshot.quote_time,
        points: Array.from(points.values()).sort((first, second) => first.tenor - second.tenor),
        scenarios: stressCurves.map(({ scenario }) => ({
            id: scenario,
            ...(scenarioMeta[scenario] ?? { name: scenario, nameRu: scenario, color: '#38bdf8' }),
        })),
    };
}

export function startEtl(date: string): Promise<EtlRun> {
    return fetchJson('/etl/runs', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ curve_date: date }),
    });
}

export function fetchEtlRuns(offset: number, limit: number, signal: AbortSignal) {
    return fetchJson<{ runs: EtlRunEntry[]; has_more: boolean }>(
        `/etl/runs?offset=${offset}&limit=${limit}`, { signal, cache: 'no-store' },
    );
}

export function fetchCurveAvailability(from: string, to: string, signal: AbortSignal): Promise<CurveAvailability> {
    const query = new URLSearchParams({ date_from: from, date_to: to });
    return fetchJson(`/curves/availability?${query}`, { signal, cache: 'no-store' });
}

export async function downloadCurve(
    from: string, to: string, curves: string[], format: 'csv' | 'xlsx',
): Promise<void> {
    const query = new URLSearchParams({ date_from: from, date_to: to, format });
    for (const curve of curves) query.append('curve', curve);
    return downloadApiFile(`/curves/export?${query}`, `curves-${from}_${to}.${format}`);
}

export async function downloadApiFile(path: string, fallbackFilename: string): Promise<void> {
    const response = await fetchApi(path);
    const filename = response.headers.get('Content-Disposition')?.match(/filename="([^"]+)"/)?.[1]
        ?? fallbackFilename;
    saveDownload(await response.blob(), filename);
}

export function saveDownload(blob: Blob, filename: string) {
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = filename;
    document.body.append(link);
    link.click();
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 0);
}
