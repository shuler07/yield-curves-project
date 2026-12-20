import { useEffect, useState, type FormEvent } from 'react';
import { getMoscowDate } from './DateSelector';
import { etlStatusLabels, fetchEtlRuns, startEtl, type EtlRunEntry } from './yieldCurveApi';

const pageSize = 25;
const timestamp = new Intl.DateTimeFormat('ru-RU', {
    dateStyle: 'short', timeStyle: 'medium', timeZone: 'Europe/Moscow',
});

function duration(run: EtlRunEntry, now: number): string {
    const end = run.finished_at ? Date.parse(run.finished_at) : now;
    const seconds = Math.max(0, Math.floor((end - Date.parse(run.started_at)) / 1000));
    const hours = Math.floor(seconds / 3600);
    const minutes = Math.floor((seconds % 3600) / 60);
    return [hours ? `${hours} ч` : '', hours || minutes ? `${minutes} мин` : '', `${seconds % 60} с`]
        .filter(Boolean).join(' ');
}

export default function EtlMonitor() {
    const [offset, setOffset] = useState(0);
    const [refresh, setRefresh] = useState(0);
    const [history, setHistory] = useState<{ offset: number; runs: EtlRunEntry[]; has_more: boolean }>();
    const [readError, setReadError] = useState('');
    const [date, setDate] = useState(getMoscowDate);
    const [pending, setPending] = useState(false);
    const [message, setMessage] = useState('');
    const [runError, setRunError] = useState('');
    const [now, setNow] = useState(Date.now);

    useEffect(() => {
        const controller = new AbortController();
        let timer: number | undefined;
        async function reload() {
            try {
                const page = await fetchEtlRuns(offset, pageSize, controller.signal);
                if (controller.signal.aborted) return;
                setHistory({ offset, ...page });
                setReadError('');
                setNow(Date.now());
            } catch (error) {
                if (controller.signal.aborted) return;
                setReadError(error instanceof Error ? error.message : 'Не удалось прочитать журнал ETL.');
            }
            if (offset === 0) timer = window.setTimeout(reload, 5_000);
        }
        void reload();
        return () => {
            controller.abort();
            window.clearTimeout(timer);
        };
    }, [offset, refresh]);

    function reloadFirstPage() {
        setOffset(0);
        setRefresh((value) => value + 1);
    }

    async function run(day: string) {
        setDate(day);
        setPending(true);
        setMessage('');
        setRunError('');
        reloadFirstPage();
        try {
            const result = await startEtl(day);
            setMessage(`${day} · ${etlStatusLabels[result.status]} · Снимков ${result.snapshot_count}, записано строк ${result.rows_saved}.`);
        } catch (error) {
            setRunError(error instanceof Error ? error.message : 'Ошибка запуска ETL.');
        } finally {
            setPending(false);
            reloadFirstPage();
        }
    }

    function submit(event: FormEvent) {
        event.preventDefault();
        void run(date);
    }

    const page = history?.offset === offset ? history : undefined;

    return (
        <div className="workspace">
            <header><h2>Мониторинг ETL</h2></header>
            <form className="workspace-card" onSubmit={submit}>
                <h3>Повторный запуск загрузки</h3>
                <div className="workspace-fields">
                    <label>Дата рыночных данных
                        <input type="date" min="2014-01-01" max={getMoscowDate()} required
                            value={date} disabled={pending} onChange={(event) => setDate(event.target.value)} />
                    </label>
                    <button className="workspace-button primary" type="submit" disabled={pending}>
                        {pending ? 'ETL выполняется…' : 'Запустить ETL'}
                    </button>
                </div>
                {message && <p role="status">{message}</p>}
                {runError && <p className="workspace-error" role="alert">{runError}</p>}
            </form>
            <section className="workspace-card">
                <div className="workspace-card-heading">
                    <h3>История запусков</h3>
                    <button className="workspace-button" type="button" onClick={() => setRefresh((value) => value + 1)}>
                        Обновить
                    </button>
                </div>
                {readError && <p className="workspace-error" role="alert">{readError}</p>}
                {!page && !readError && <p role="status">Загрузка журнала…</p>}
                {page && (page.runs.length === 0 ? <p>Запуски не найдены.</p> :
                    <div className="workspace-table-scroll">
                        <table className="workspace-table">
                            <thead><tr>
                                <th scope="col">Дата данных</th>
                                <th scope="col">Начало, МСК</th>
                                <th scope="col">Длительность</th>
                                <th scope="col">Статус</th>
                                <th scope="col">Обработано / записано</th>
                                <th scope="col">Подробности</th>
                            </tr></thead>
                            <tbody>
                                {page.runs.map((entry) => (
                                    <tr key={entry.id}>
                                        <th scope="row">{entry.date_from === entry.date_to
                                            ? entry.date_from : `${entry.date_from} — ${entry.date_to}`}</th>
                                        <td>{timestamp.format(new Date(entry.started_at))}</td>
                                        <td>{duration(entry, now)}</td>
                                        <td><span className={`etl-status ${entry.status}`}>{etlStatusLabels[entry.status]}</span></td>
                                        <td>{entry.rows_processed} / {entry.rows_saved}</td>
                                        <td>
                                            <details>
                                                <summary>{entry.error ? 'Ошибка загрузки' : 'Детали запуска'}</summary>
                                                <div className="etl-details">
                                                    <p>{entry.run_type === 'manual' ? 'Ручной запуск' : 'По расписанию'}</p>
                                                    <p>ID {entry.id}</p>
                                                    {entry.finished_at && <p>Завершён {timestamp.format(new Date(entry.finished_at))} МСК</p>}
                                                    {entry.reason && <p>{entry.reason}</p>}
                                                    {entry.error && <p className="workspace-error">{entry.error}</p>}
                                                    {entry.date_from === entry.date_to && entry.status !== 'running' &&
                                                        <button type="button" className="workspace-button" disabled={pending}
                                                            onClick={() => void run(entry.date_from)}>Повторить за эту дату</button>}
                                                </div>
                                            </details>
                                        </td>
                                    </tr>
                                ))}
                            </tbody>
                        </table>
                    </div>
                )}
                {(offset > 0 || page?.has_more) && <div className="workspace-actions">
                    <button type="button" className="workspace-button" disabled={!offset}
                        onClick={() => setOffset(offset - pageSize)}>Назад</button>
                    <span>Страница {offset / pageSize + 1}</span>
                    <button type="button" className="workspace-button" disabled={!page?.has_more}
                        onClick={() => setOffset(offset + pageSize)}>Далее</button>
                </div>}
            </section>
        </div>
    );
}
