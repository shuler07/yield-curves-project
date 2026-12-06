import {
    LineChart,
    Line,
    XAxis,
    YAxis,
    CartesianGrid,
    Tooltip,
    Legend,
    ResponsiveContainer,
} from 'recharts';
import { formatRate, formatTenor, type CurvePoint, type StressScenario } from './yieldCurveApi';
import '../styles/YieldCurveChart.css';

interface YieldCurveChartProps {
    points: CurvePoint[];
    scenarios: StressScenario[];
    showBase: boolean;
    chartType: 'step' | 'scatter';
}

export default function YieldCurveChart({ points, scenarios, showBase, chartType }: YieldCurveChartProps) {
    const chartData = points.map(({ tenor, baseline, rates }) => ({ tenor, baseline, ...rates }));
    const step = chartType === 'step';

    return (
        <div className="yield-chart">
            <ResponsiveContainer width="100%" height="100%">
                <LineChart data={chartData} margin={{ top: 20, right: 24, left: 12, bottom: 36 }}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#374151" />
                    <XAxis
                        dataKey="tenor"
                        type="number"
                        domain={[0, 'dataMax']}
                        stroke="#9ca3af"
                        label={{ value: 'Срок, лет', position: 'insideBottom', offset: -12, fill: '#9ca3af' }}
                    />
                    <YAxis
                        stroke="#9ca3af"
                        label={{ value: 'Ставка, %', angle: -90, position: 'insideLeft', fill: '#9ca3af' }}
                        domain={['auto', 'auto']}
                    />
                    <Tooltip
                        labelFormatter={(value) => `Срок · ${formatTenor(Number(value))}`}
                        formatter={(value) => `${formatRate(Number(value))} %`}
                        contentStyle={{ backgroundColor: '#111827', borderColor: '#374151', borderRadius: '0.5rem' }}
                        labelStyle={{ color: '#e5e7eb' }}
                    />
                    <Legend />
                    {showBase && (
                        <Line
                            type="stepAfter"
                            dataKey="baseline"
                            name="Базовая кривая"
                            stroke="#f8fafc"
                            strokeOpacity={step ? 1 : 0}
                            strokeWidth={2.5}
                            legendType="circle"
                            dot={{ fill: '#f8fafc', r: step ? 2.5 : 4.5 }}
                        />
                    )}
                    {scenarios.map(({ id, nameRu, color }) => (
                        <Line
                            key={id}
                            type="stepAfter"
                            dataKey={id}
                            name={nameRu}
                            stroke={color}
                            strokeOpacity={step ? 1 : 0}
                            legendType="circle"
                            strokeWidth={2}
                            strokeDasharray="5 5"
                            dot={{ fill: color, r: step ? 2 : 4 }}
                        />
                    ))}
                </LineChart>
            </ResponsiveContainer>
        </div>
    );
}
