import { HomeView } from "@/features/home/HomeView";
import { Link } from "react-router-dom";
import { PageTitle } from "@/components/PageTitle";

export function HomePage() {
  return (
    <section>
      <PageTitle>Home</PageTitle>
      <p className="mt-1 text-sm">
        <Link to="/wrapped" className="text-brand-600 underline dark:text-brand-500">
          See your Wrapped
        </Link>
      </p>
      <HomeView />
    </section>
  );
}
