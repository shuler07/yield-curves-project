import { useState, type FormEvent } from 'react';
import { getMoscowDate } from './DateSelector';
import { downloadCustomCurves, type ScenarioSummary } from './scenarioApi';

export default function CustomCurveExport({ scenarios }: { scenarios: ScenarioSummary[] }) {
    const [from, setFrom] = useState(getMoscowDate);
    const [to, setTo] = useState(getMoscowDate);
    const [ids, setIds] = useState<string[]>([]);
    const [format, setFormat] = useState<'csv' | 'xlsx'>('xlsx');
    const [pending, setPending] = useState(false);
    const [error, setError] = useState('');

    async function download(event: FormEvent) {
        event.preventDefault();
        setError('');
        setPending(true);
        try {
            await downloadCustomCurves(ids, from, to, format);
        } catch (failure) {
            setError(failure instanceof Error ? failure.message : 'Не удалось скачать кривые.');
        } finally {
            setPending(false);
        }
    }

    return (
        <form className="workspace-card" onSubmit={(event) => void download(event)}>
            <h3>Выгрузка расчётов за период</h3>
            <div className="workspace-fields">
                <label>Дата с
                    <input type="date" value={from} max={to} required disabled={pending}
                        onChange={(event) => setFrom(event.target.value)} />
                </label>
                <label>Дата по
                    <input type="date" value={to} min={from} required disabled={pending}
                        onChange={(event) => setTo(event.target.value)} />
                </label>
                <label>Формат
                    <select value={format} disabled={pending} onChange={(event) => setFormat(event.target.value === 'csv' ? 'csv' : 'xlsx')}>
                        <option value="xlsx">Excel (XLSX)</option>
                        <option value="csv">CSV</option>
                    </select>
                </label>
            </div>
            <fieldset className="workspace-options">
                <legend>Сценарии для выгрузки</legend>
                {scenarios.map((scenario) => (
                    <label key={scenario.scenario_id}>
                        <input type="checkbox" checked={ids.includes(scenario.scenario_id)} disabled={pending}
                            onChange={(event) => {
                                const checked = event.target.checked;
                                setIds((previous) => checked
                                    ? [...previous, scenario.scenario_id]
                                    : previous.filter((id) => id !== scenario.scenario_id));
                            }} />
                        {scenario.name}{scenario.is_active ? '' : ' (архив)'}
                    </label>
                ))}
            </fieldset>
            <button type="submit" className="workspace-button primary" disabled={!ids.length || pending}>
                {pending ? 'Подготовка файла…' : 'Скачать расчёты'}
            </button>
            {error && <p className="workspace-error" role="alert">{error}</p>}
        </form>
    );
}
