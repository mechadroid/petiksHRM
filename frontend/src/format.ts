// Plain dates are built from their parts, so a time zone can never move them a day.
const asDate = (value: string) => {
  const [y, m, d] = value.split("-").map(Number);
  return new Date(y, m - 1, d);
};

export const day = (value: string) =>
  asDate(value).toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short", year: "numeric" });

export const span = (start: string, end: string) => (start === end ? day(start) : `${day(start)} to ${day(end)}`);

export const when = (value: string) =>
  new Date(value).toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });

export const count = (days: number) => `${days} ${days === 1 ? "day" : "days"}`;
