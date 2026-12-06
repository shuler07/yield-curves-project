import { Calendar } from 'lucide-react';
import '../styles/DateSelector.css';

const firstYear = 2014;
const monthNames = [
    'Январь', 'Февраль', 'Март', 'Апрель', 'Май', 'Июнь',
    'Июль', 'Август', 'Сентябрь', 'Октябрь', 'Ноябрь', 'Декабрь',
];
const weekdays = ['Пн', 'Вт', 'Ср', 'Чт', 'Пт', 'Сб', 'Вс'];
const moscowDateFormat = new Intl.DateTimeFormat('en-CA', {
    timeZone: 'Europe/Moscow',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
});

export function getMoscowDate(): string {
    const parts = Object.fromEntries(
        moscowDateFormat.formatToParts(new Date()).map(({ type, value }) => [type, value])
    );
    return `${parts.year}-${parts.month}-${parts.day}`;
}

function lastDay(year: number, month: number, today: string): number {
    const [currentYear, currentMonth, currentDay] = today.split('-').map(Number);
    if (year === currentYear && month === currentMonth) return currentDay;
    return new Date(Date.UTC(year, month, 0)).getUTCDate();
}

function isoDate(year: number, month: number, day: number): string {
    return `${year}-${String(month).padStart(2, '0')}-${String(day).padStart(2, '0')}`;
}

interface DateSelectorProps {
    date: string;
    onChange: (date: string) => void;
    disabled: boolean;
    label?: string;
    availableDates?: ReadonlySet<string>;
}

export default function DateSelector({
    date, onChange, disabled, label = 'Дата кривой', availableDates,
}: DateSelectorProps) {
    const today = getMoscowDate();
    const [currentYear, currentMonth] = today.split('-').map(Number);
    const [year, month, day] = date.split('-').map(Number);
    const monthCount = year === currentYear ? currentMonth : 12;
    const dayCount = lastDay(year, month, today);
    const firstWeekday = (new Date(Date.UTC(year, month - 1, 1)).getUTCDay() + 6) % 7;

    function changeDate(nextYear: number, nextMonth: number, nextDay: number) {
        const validMonth = nextYear === currentYear ? Math.min(nextMonth, currentMonth) : nextMonth;
        const validDay = Math.min(nextDay, lastDay(nextYear, validMonth, today));
        onChange(isoDate(nextYear, validMonth, validDay));
    }

    return (
        <div>
            <h3 className="date-selector-header">
                <Calendar className="date-selector-icon" aria-hidden="true" />
                <span className="date-selector-title">{label}</span>
            </h3>
            <div className={`date-selector-fields${availableDates ? ' date-selector-month-fields' : ''}`}>
                {!availableDates && <label>
                    <span>День</span>
                    <select disabled={disabled} value={day}
                        onChange={(event) => changeDate(year, month, Number(event.target.value))}>
                        {Array.from({ length: dayCount }, (_, index) => (
                            <option key={index + 1} value={index + 1}>{index + 1}</option>
                        ))}
                    </select>
                </label>}
                <label>
                    <span>Месяц</span>
                    <select disabled={disabled} value={month}
                        onChange={(event) => changeDate(year, Number(event.target.value), day)}>
                        {monthNames.slice(0, monthCount).map((name, index) => (
                            <option key={name} value={index + 1}>{name}</option>
                        ))}
                    </select>
                </label>
                <label>
                    <span>Год</span>
                    <select disabled={disabled} value={year}
                        onChange={(event) => changeDate(Number(event.target.value), month, day)}>
                        {Array.from({ length: currentYear - firstYear + 1 }, (_, index) => {
                            const optionYear = currentYear - index;
                            return <option key={optionYear} value={optionYear}>{optionYear}</option>;
                        })}
                    </select>
                </label>
            </div>
            {availableDates && (
                <div className="date-calendar" role="group" aria-label={label}>
                    {weekdays.map((weekday) => <span key={weekday}>{weekday}</span>)}
                    {Array.from({ length: dayCount }, (_, index) => {
                        const buttonDate = isoDate(year, month, index + 1);
                        const available = availableDates.has(buttonDate);
                        return (
                            <button
                                key={buttonDate}
                                type="button"
                                className={`date-calendar-day${available ? ' available' : ''}`}
                                style={index === 0 ? { gridColumnStart: firstWeekday + 1 } : undefined}
                                aria-label={available ? `${buttonDate} · есть данные` : buttonDate}
                                aria-pressed={day === index + 1}
                                disabled={disabled}
                                onClick={() => onChange(buttonDate)}
                            >
                                {index + 1}
                            </button>
                        );
                    })}
                </div>
            )}
        </div>
    );
}
