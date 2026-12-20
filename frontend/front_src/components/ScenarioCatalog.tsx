import { useState } from 'react';
import { BucketTable, type EditorSeed } from './ScenarioEditor';
import { useScenarioCatalog, useScenarioVersions } from './useScenarioCatalog';

const dateTime = new Intl.DateTimeFormat('ru-RU', {
    dateStyle: 'short', timeStyle: 'short', timeZone: 'Europe/Moscow',
});

export default function ScenarioCatalog({ onOpen, onCreate }: {
    onOpen: (seed: EditorSeed) => void;
    onCreate: () => void;
}) {
    const scenarios = useScenarioCatalog();
    const [id, setId] = useState('');
    const [version, setVersion] = useState<number>();
    const versions = useScenarioVersions(id);
    const revisions = versions && 'data' in versions ? versions.data : [];
    const selected = revisions.find((revision) => revision.version === version) ?? revisions[0];

    return (
        <div className="workspace">
            <header><h2>Пользовательские сценарии</h2></header>
            <section className="workspace-card">
                <div className="workspace-card-heading">
                    <h3>Справочник</h3>
                    <button className="workspace-button primary" type="button" onClick={onCreate}>Новый сценарий</button>
                </div>
                {!scenarios && <p role="status">Загрузка сценариев…</p>}
                {scenarios && ('error' in scenarios ? <p className="workspace-error" role="alert">{scenarios.error}</p>
                    : scenarios.data.length === 0 ? <p>Сохранённых сценариев пока нет.</p>
                    : <div className="workspace-table-scroll">
                        <table className="workspace-table">
                            <thead><tr>
                                <th scope="col">Название</th><th scope="col">Дата кривой</th>
                                <th scope="col">Версия</th><th scope="col">Обновлено, МСК</th><th scope="col">Действие</th>
                            </tr></thead>
                            <tbody>
                                {scenarios.data.map((scenario) => (
                                    <tr key={scenario.scenario_id}>
                                        <th scope="row">{scenario.name}</th>
                                        <td>{scenario.curve_date}</td>
                                        <td>{scenario.version}</td>
                                        <td>{dateTime.format(new Date(scenario.created_at))}</td>
                                        <td><button type="button" className="workspace-button"
                                            aria-pressed={id === scenario.scenario_id}
                                            aria-label={`Открыть сценарий «${scenario.name}»`}
                                            onClick={() => { setId(scenario.scenario_id); setVersion(undefined); }}>
                                            Открыть
                                        </button></td>
                                    </tr>
                                ))}
                            </tbody>
                        </table>
                    </div>
                )}
            </section>
            {id && <section className="workspace-card" aria-label="Параметры сценария">
                {!versions && <p role="status">Загрузка версий…</p>}
                {versions && 'error' in versions && <p className="workspace-error" role="alert">{versions.error}</p>}
                {selected && <>
                    <div className="workspace-card-heading">
                        <h3>{selected.name}</h3>
                        <label className="workspace-inline-field">Версия
                            <select value={selected.version} onChange={(event) => setVersion(Number(event.target.value))}>
                                {revisions.map((revision) => (
                                    <option key={revision.version} value={revision.version}>
                                        {revision.version} · {dateTime.format(new Date(revision.created_at))}
                                        {revision === revisions[0] ? ' (текущая)' : ''}
                                    </option>
                                ))}
                            </select>
                        </label>
                    </div>
                    <p className="workspace-muted">Дата кривой {selected.curve_date}</p>
                    <BucketTable buckets={selected.buckets} />
                    <div className="workspace-actions">
                        {selected === revisions[0] && <button className="workspace-button primary" type="button"
                            onClick={() => onOpen({ scenario: selected, copy: false })}>Редактировать</button>}
                        <button className="workspace-button" type="button"
                            onClick={() => onOpen({ scenario: selected, copy: true })}>Использовать в новом сценарии</button>
                    </div>
                </>}
            </section>}
        </div>
    );
}
