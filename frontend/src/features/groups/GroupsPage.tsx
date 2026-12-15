import { useMemo, useState } from "react";
import { PageTitle } from "@/components/PageTitle";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { ErrorMessage } from "@/components/ErrorMessage";
import { Spinner } from "@/components/Spinner";
import { useCreateGroup, useGroups } from "./api";
import { GroupProgress } from "./ProgressBar";
import { GROUP_SORTS, type GroupSort, sortGroups } from "./sort";
import { field, primary } from "./ui";
import { useCurrentModule, useModulePath } from "@/modules/useCurrentModule";

/** All groups, and a form to start a new one (members are added on its page). */
export function GroupsPage() {
  const mp = useModulePath();
  const groups = useGroups(useCurrentModule().id);
  const create = useCreateGroup();
  const navigate = useNavigate();
  const [name, setName] = useState("");
  const [params, setParams] = useSearchParams();
  const requested = params.get("sort");
  const sort: GroupSort = GROUP_SORTS.some((o) => o.value === requested)
    ? (requested as GroupSort)
    : "name";
  const sorted = useMemo(
    () => sortGroups(groups.data ?? [], sort),
    [groups.data, sort],
  );
  return (
    <section className="mt-4 space-y-4">
      <PageTitle>Groups</PageTitle>
      <p className="max-w-prose text-sm text-slate-600 dark:text-slate-400">
        A group combines library entries (seasons, movies, spin-offs, a manga
        ...) into one series with shared progress. Show them in the library with
        the Group toggle.
      </p>
      <form
        className="flex flex-wrap items-center gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          create.mutate(
            { name },
            { onSuccess: (g) => g && navigate(mp(`/groups/${g.id}`)) },
          );
        }}
      >
        <input
          aria-label="New group name"
          placeholder="New group name"
          value={name}
          maxLength={200}
          onChange={(e) => setName(e.target.value)}
          className={`${field} w-72`}
        />
        <button
          type="submit"
          disabled={create.isPending || !name.trim()}
          className={primary}
        >
          Create group
        </button>
      </form>
      {create.isError && <ErrorMessage error={create.error} />}
      {(groups.data?.length ?? 0) > 1 && (
        <label className="flex items-center gap-2 text-sm text-slate-600 dark:text-slate-400">
          Sort by
          <select
            aria-label="Sort groups"
            value={sort}
            onChange={(e) =>
              setParams(
                (prev) => {
                  const next = new URLSearchParams(prev);
                  if (e.target.value === "name") next.delete("sort");
                  else next.set("sort", e.target.value);
                  return next;
                },
                { replace: true },
              )
            }
            className={field}
          >
            {GROUP_SORTS.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </select>
        </label>
      )}
      {groups.isPending ? (
        <Spinner label="Loading groups" />
      ) : groups.isError ? (
        <ErrorMessage error={groups.error} />
      ) : groups.data.length === 0 ? (
        <p className="text-slate-500">No groups yet.</p>
      ) : (
        <ul
          aria-label="Groups"
          className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3"
        >
          {sorted.map((g) => (
            <li
              key={g.id}
              className="space-y-2 rounded-lg border border-slate-200 bg-white p-3 dark:border-slate-800 dark:bg-slate-900"
            >
              <Link
                to={mp(`/groups/${g.id}`)}
                className="font-medium hover:text-brand-600 dark:hover:text-brand-500"
              >
                {g.name}
              </Link>
              <p className="text-sm text-slate-500">
                {g.member_count} {g.member_count === 1 ? "entry" : "entries"}
              </p>
              <GroupProgress
                label={`Progress of ${g.name}`}
                done={g.completed_units}
                total={g.total_units}
                unknown={g.unknown_total_members}
              />
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
