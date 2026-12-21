import { downloadApiFile, fetchJson } from './yieldCurveApi';

const scenariosPath = '/custom/scenarios';
export const maxTenor = 100;
export const maxBuckets = 100;

export interface Bucket {
    lower_years: string;
    upper_years: string;
    absolute_rate_pct: string;
    shock_bps: string;
}

export interface BucketResult extends Bucket {
    bucket_index: number;
    tenor_years: string;
    stressed_rate_pct: string;
    discount_factor: string;
}

interface Curve {
    curve_date: string;
    quote_time: string;
    points: BucketResult[];
}

export interface ScenarioSummary {
    scenario_id: string;
    version: number;
    name: string;
    description: string | null;
    is_active: boolean;
    curve_date: string;
    created_at: string;
}

export interface ScenarioRevision extends ScenarioSummary {
    buckets: Bucket[];
}

type ScenarioInput = Pick<ScenarioRevision, 'name' | 'description' | 'curve_date' | 'buckets'>;

function jsonBody(method: string, data: object): RequestInit {
    return {
        method,
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(data),
    };
}

export function calculateScenario(buckets: Bucket[]) {
    return fetchJson<{ points: BucketResult[] }>(`${scenariosPath}/calculate`, jsonBody('POST', { buckets }));
}

export function saveScenario(payload: ScenarioInput, previous?: ScenarioSummary) {
    return previous
        ? fetchJson<ScenarioRevision>(`${scenariosPath}/${previous.scenario_id}`, jsonBody('PUT', {
            ...payload, expected_version: previous.version,
        }))
        : fetchJson<ScenarioRevision>(scenariosPath, jsonBody('POST', payload));
}

export function fetchScenarios(signal: AbortSignal) {
    return fetchJson<ScenarioSummary[]>(scenariosPath, { signal, cache: 'no-store' });
}

export function fetchScenarioVersions(id: string, signal: AbortSignal) {
    return fetchJson<ScenarioRevision[]>(`${scenariosPath}/${id}/versions`, { signal, cache: 'no-store' });
}

export function setScenarioActive(scenario: ScenarioSummary, isActive: boolean) {
    return fetchJson<ScenarioRevision>(
        `${scenariosPath}/${scenario.scenario_id}`, jsonBody('PATCH', { is_active: isActive }),
    );
}

export function calculateSavedCurve(scenario: ScenarioSummary, date: string) {
    return fetchJson<Curve>(
        `${scenariosPath}/${scenario.scenario_id}/calculate`,
        jsonBody('POST', { curve_date: date, version: scenario.version }),
    );
}

export function downloadCustomCurves(ids: string[], from: string, to: string, format: 'csv' | 'xlsx') {
    const query = new URLSearchParams({ date_from: from, date_to: to, format });
    ids.forEach((id) => query.append('scenario_id', id));
    return downloadApiFile(`/custom/export?${query}`, `custom-curves-${from}_${to}.${format}`);
}
