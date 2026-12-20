import { fetchJson } from './yieldCurveApi';

export const maxTenor = 999999.999999;

export interface Bucket {
    start_years: string;
    end_years: string;
    rate_pct: string;
    shift_bps: string;
}

export interface BucketResult extends Bucket {
    stressed_rate_pct: string;
}

export interface ScenarioSummary {
    scenario_id: string;
    version: number;
    name: string;
    curve_date: string;
    created_at: string;
}

export interface ScenarioRevision extends ScenarioSummary {
    buckets: Bucket[];
}

type ScenarioInput = Pick<ScenarioRevision, 'name' | 'curve_date' | 'buckets'>;

function jsonBody(method: string, data: object): RequestInit {
    return {
        method,
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(data),
    };
}

export function calculateScenario(buckets: Bucket[]) {
    return fetchJson<{ buckets: BucketResult[] }>('/scenarios/calculate', jsonBody('POST', { buckets }));
}

export function saveScenario(payload: ScenarioInput, previous?: ScenarioSummary) {
    return previous
        ? fetchJson<ScenarioRevision>(`/scenarios/${previous.scenario_id}`, jsonBody('PUT', {
            ...payload, expected_version: previous.version,
        }))
        : fetchJson<ScenarioRevision>('/scenarios', jsonBody('POST', payload));
}

export function fetchScenarios(signal: AbortSignal) {
    return fetchJson<ScenarioSummary[]>('/scenarios', { signal, cache: 'no-store' });
}

export function fetchScenarioVersions(id: string, signal: AbortSignal) {
    return fetchJson<ScenarioRevision[]>(`/scenarios/${id}/versions`, { signal, cache: 'no-store' });
}

export function fetchSavedCurve(scenario: ScenarioSummary) {
    return fetchJson<{ buckets: BucketResult[] }>(
        `/scenarios/${scenario.scenario_id}/versions/${scenario.version}/curve`,
    );
}
