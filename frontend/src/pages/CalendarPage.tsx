import { CalendarFeedCard } from "@/features/calendar/CalendarFeedCard";
import { CalendarView } from "@/features/calendar/CalendarView";

export function CalendarPage() {
  return (
    <section>
      <h1 className="text-2xl font-semibold">Calendar</h1>
      <CalendarView />
      <CalendarFeedCard />
    </section>
  );
}
