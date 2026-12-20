import { CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { formatTenor } from './yieldCurveApi';

export interface SeriesPoint {
    tenor: number;
    rate: number | null;
}

export interface ChartSeries {
    id: string;
    label: string;
    points: SeriesPoint[];
    color: string;
    bucketed?: boolean;
}

export interface BucketSegment {
    start: number;
    end: number;
    rate: number;
}

export function bucketSeries(segments: BucketSegment[]): SeriesPoint[] {
    return segments.flatMap(({ start, end, rate }, index) => {
        const previous = segments[index - 1];
        const gap = previous && previous.end < start
            ? [{ tenor: (previous.end + start) / 2, rate: null }]
            : [];
        return [...gap, { tenor: start, rate }, { tenor: end, rate }];
    });
}

const preciseRate = new Intl.NumberFormat('ru-RU', { minimumFractionDigits: 2, maximumFractionDigits: 8 });

export function formatScenarioRate(value: string | number) {
    return preciseRate.format(Number(value));
}

export default function SeriesChart({ series }: { series: ChartSeries[] }) {
    return (
        <div className="workspace-chart">
            <ResponsiveContainer width="100%" height="100%">
                <LineChart margin={{ top: 16, right: 24, left: 18, bottom: 20 }}>
                    <CartesianGrid stroke="#374151" strokeDasharray="3 3" />
                    <XAxis dataKey="tenor" type="number" domain={['dataMin', 'dataMax']}
                        allowDuplicatedCategory={false} stroke="#9ca3af" tickFormatter={formatTenor}
                        label={{ value: 'Срок, лет', position: 'insideBottom', offset: -8, fill: '#9ca3af' }} />
                    <YAxis domain={['auto', 'auto']} stroke="#9ca3af"
                        label={{ value: 'Ставка, %', angle: -90, position: 'insideLeft', fill: '#9ca3af' }} />
                    <Tooltip
                        labelFormatter={(value) => `Срок · ${formatTenor(Number(value))}`}
                        formatter={(value) => `${formatScenarioRate(Number(value))} %`}
                        contentStyle={{ backgroundColor: '#111827', borderColor: '#374151' }}
                    />
                    <Legend verticalAlign="top" />
                    {series.map(({ id, label, points, color, bucketed }) => (
                        <Line key={id} data={points} dataKey="rate" type="linear" name={label}
                            stroke={color} strokeWidth={2} dot={bucketed ? false : { r: 3 }}
                            isAnimationActive={false} />
                    ))}
                </LineChart>
            </ResponsiveContainer>
        </div>
    );
}
