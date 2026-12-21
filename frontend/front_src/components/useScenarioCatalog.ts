import { useEffect, useState } from 'react';
import { fetchScenarios, fetchScenarioVersions, type ScenarioRevision, type ScenarioSummary } from './scenarioApi';

type ReadState<T> = { data: T } | { error: string };

export function useScenarioCatalog(revision = 0) {
    const [state, setState] = useState<ReadState<ScenarioSummary[]>>();
    useEffect(() => {
        const controller = new AbortController();
        fetchScenarios(controller.signal).then(
            (data) => { if (!controller.signal.aborted) setState({ data }); },
            (error: Error) => { if (!controller.signal.aborted) setState({ error: error.message }); },
        );
        return () => controller.abort();
    }, [revision]);
    return state;
}

export function useScenarioVersions(id: string, revision = 0) {
    const [state, setState] = useState<{ id: string; result: ReadState<ScenarioRevision[]> }>();
    useEffect(() => {
        if (!id) return;
        const controller = new AbortController();
        fetchScenarioVersions(id, controller.signal).then(
            (data) => { if (!controller.signal.aborted) setState({ id, result: { data } }); },
            (error: Error) => { if (!controller.signal.aborted) setState({ id, result: { error: error.message } }); },
        );
        return () => controller.abort();
    }, [id, revision]);
    return state?.id === id ? state.result : undefined;
}
