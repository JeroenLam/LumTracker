import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { ApiError } from "@/api/client";
import { ErrorMessage } from "@/components/ErrorMessage";
import { Spinner } from "@/components/Spinner";
import { useDeleteGroup, useGroup, useUpdateGroup, type Group } from "./api";
import { GroupManager } from "./GroupManager";
import { GroupProgress } from "./ProgressBar";
import { field, primary, secondary } from "./ui";
import { useModulePath } from "@/modules/useCurrentModule";

export function GroupPage() {
  const mp = useModulePath();
  const id = Number(useParams().id);
  const group = useGroup(id);
  if (
    Number.isNaN(id) ||
    id <= 0 ||
    (group.isError &&
      group.error instanceof ApiError &&
      group.error.status === 404)
  ) {
    return (
      <div className="space-y-2 p-6 text-center">
        <h1 className="text-2xl font-semibold">Group not found</h1>
        <Link to={mp("/groups")} className="text-brand-600 underline">
          Back to groups
        </Link>
      </div>
    );
  }
  if (group.isPending) return <Spinner label="Loading group" />;
  if (group.isError) return <ErrorMessage error={group.error} />;
  return <Detail group={group.data} />;
}

function Detail({ group }: { group: Group }) {
  const mp = useModulePath();
  const update = useUpdateGroup(group.id);
  const remove = useDeleteGroup();
  const navigate = useNavigate();
  const [name, setName] = useState<string | null>(null);

  return (
    <article className="mt-4 space-y-6">
      <header className="space-y-3">
        <p className="text-sm">
          <Link
            to={mp("/groups")}
            className="text-brand-600 underline dark:text-brand-500"
          >
            All groups
          </Link>
        </p>
        {name === null ? (
          <div className="flex flex-wrap items-center gap-3">
            <h1 className="text-2xl font-bold">{group.name}</h1>
            <button
              type="button"
              onClick={() => setName(group.name)}
              className={secondary}
            >
              Rename
            </button>
            <button
              type="button"
              disabled={remove.isPending}
              onClick={() => {
                if (
                  window.confirm(
                    `Delete the group "${group.name}"? Its entries stay in your library.`,
                  )
                ) {
                  remove.mutate(group.id, {
                    onSuccess: () => navigate(mp("/groups")),
                  });
                }
              }}
              className={secondary}
            >
              Delete group
            </button>
          </div>
        ) : (
          <form
            className="flex flex-wrap items-center gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              update.mutate({ name }, { onSuccess: () => setName(null) });
            }}
          >
            <input
              aria-label="Group name"
              value={name}
              maxLength={200}
              autoFocus
              onChange={(e) => setName(e.target.value)}
              className={`${field} w-72`}
            />
            <button
              type="submit"
              disabled={update.isPending || !name.trim()}
              className={primary}
            >
              Save
            </button>
            <button
              type="button"
              onClick={() => setName(null)}
              className={secondary}
            >
              Cancel
            </button>
          </form>
        )}
        {(update.isError || remove.isError) && (
          <ErrorMessage error={update.error ?? remove.error} />
        )}
        <div className="max-w-md">
          <GroupProgress
            label={`Progress of ${group.name}`}
            done={group.completed_units}
            total={group.total_units}
            unknown={group.unknown_total_members}
          />
          <p className="mt-1 text-xs text-slate-500">
            {group.member_count}{" "}
            {group.member_count === 1 ? "entry" : "entries"} ·{" "}
            {group.completed_members} completed
          </p>
        </div>
      </header>
      <GroupManager group={group} />
    </article>
  );
}
