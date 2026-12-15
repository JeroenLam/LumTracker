import { Link } from "react-router-dom";
import { useModulePath } from "@/modules/useCurrentModule";

export function NotFoundPage() {
  const mp = useModulePath();
  return (
    <section className="py-16 text-center">
      <h1 className="text-2xl font-semibold">Page not found</h1>
      <Link to={mp("/library")} className="mt-4 inline-block text-brand-600 underline">
        Back to your library
      </Link>
    </section>
  );
}
