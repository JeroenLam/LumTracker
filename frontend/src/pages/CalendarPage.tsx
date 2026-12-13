import { CalendarFeedCard } from "@/features/calendar/CalendarFeedCard";
import { PageTitle } from "@/components/PageTitle";
import { CalendarView } from "@/features/calendar/CalendarView";

export function CalendarPage() {
  return (
    <section>
      <PageTitle>Calendar</PageTitle>
      <CalendarView />
      <CalendarFeedCard />
    </section>
  );
}
