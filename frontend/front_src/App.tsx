import { useEffect, useState } from 'react';
import { BarChart3, BookOpen, TrendingUp } from 'lucide-react';
import Dashboard from './components/Dashboard';
import apiDocsUrl from '../../docs/api/index.html?url&no-inline';
import './styles/App.css';

function App() {
    const [showDocs, setShowDocs] = useState(() => window.location.hash === '#docs');

    useEffect(() => {
        const updatePage = () => setShowDocs(window.location.hash === '#docs');
        window.addEventListener('hashchange', updatePage);
        return () => window.removeEventListener('hashchange', updatePage);
    }, []);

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
                            <a href="#dashboard" className={`nav-tab ${showDocs ? '' : 'active'}`}
                                aria-current={showDocs ? undefined : 'page'}>
                                <BarChart3 className="nav-tab-icon" aria-hidden="true" />
                                Дашборд
                            </a>
                            <a href="#docs" className={`nav-tab ${showDocs ? 'active' : ''}`}
                                aria-current={showDocs ? 'page' : undefined}>
                                <BookOpen className="nav-tab-icon" aria-hidden="true" />
                                Документация
                            </a>
                        </nav>
                    </div>
                </div>
            </header>

            <main className="main">
                <Dashboard visible={!showDocs} />
                {showDocs && (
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
