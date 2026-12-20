import { useEffect, useState } from 'react';
import { Activity, BarChart3, BookOpen, FolderOpen, GitCompare, SlidersHorizontal, TrendingUp } from 'lucide-react';
import Dashboard from './components/Dashboard';
import CurveComparison from './components/CurveComparison';
import EtlMonitor from './components/EtlMonitor';
import ScenarioCatalog from './components/ScenarioCatalog';
import ScenarioEditor, { type EditorSeed } from './components/ScenarioEditor';
import apiDocsUrl from '../../docs/api/index.html?url&no-inline';
import './styles/App.css';
import './styles/Workspace.css';

const pages = [
    { id: 'dashboard', title: 'Дашборд', icon: BarChart3 },
    { id: 'editor', title: 'Конструктор', icon: SlidersHorizontal },
    { id: 'scenarios', title: 'Сценарии', icon: FolderOpen },
    { id: 'comparison', title: 'Сравнение', icon: GitCompare },
    { id: 'etl', title: 'Мониторинг ETL', icon: Activity },
    { id: 'docs', title: 'Документация', icon: BookOpen },
] as const;

function currentPage() {
    return pages.find(({ id }) => window.location.hash === `#${id}`)?.id ?? 'dashboard';
}

function App() {
    const [page, setPage] = useState(currentPage);
    const [editor, setEditor] = useState<{ key: number; seed?: EditorSeed }>({ key: 0 });

    useEffect(() => {
        const updatePage = () => setPage(currentPage());
        window.addEventListener('hashchange', updatePage);
        return () => window.removeEventListener('hashchange', updatePage);
    }, []);

    function openEditor(seed?: EditorSeed) {
        setEditor((previous) => ({ key: previous.key + 1, seed }));
        window.location.hash = 'editor';
    }

    return (
        <div className="app">
            <header className="nav">
                <div className="nav-container">
                    <div className="nav-content">
                        <div className="nav-brand">
                            <div className="nav-logo">
                                <TrendingUp className="nav-logo-icon" aria-hidden="true" />
                            </div>
                            <h1 className="nav-title">IRRBB Monitor</h1>
                        </div>
                        <nav className="nav-tabs" aria-label="Разделы">
                            {pages.map(({ id, title, icon: Icon }) => (
                                <a key={id} href={`#${id}`} className={`nav-tab ${page === id ? 'active' : ''}`}
                                    aria-current={page === id ? 'page' : undefined}>
                                    <Icon className="nav-tab-icon" aria-hidden="true" />
                                    {title}
                                </a>
                            ))}
                        </nav>
                    </div>
                </div>
            </header>

            <main className="main">
                <Dashboard visible={page === 'dashboard'} />
                <div hidden={page !== 'editor'}>
                    <ScenarioEditor key={editor.key} seed={editor.seed} />
                </div>
                {page === 'scenarios' && <ScenarioCatalog onOpen={openEditor} onCreate={() => openEditor()} />}
                {page === 'comparison' && <CurveComparison />}
                {page === 'etl' && <EtlMonitor />}
                {page === 'docs' && (
                    <iframe
                        className="documentation-page"
                        title="Справочник Yield Curves API"
                        src={apiDocsUrl}
                    />
                )}
            </main>
        </div>
    );
}

export default App;
