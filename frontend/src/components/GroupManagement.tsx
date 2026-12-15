import { type FormEvent, useCallback, useEffect, useState } from "react";
import { UserIdentifierCombobox } from "@/components/UserIdentifierCombobox";
import {
  addGroupMember,
  ApiError,
  createGroup,
  deleteGroup,
  listGroups,
  removeGroupMember,
  type GroupItem,
} from "@/lib/api";

interface GroupManagementProps {
  token: string;
  onUnauthorized: () => void;
}

function formatDateTime(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) {
    return iso;
  }
  return date.toLocaleString("en-US", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function GroupManagement({ token, onUnauthorized }: GroupManagementProps) {
  const [groups, setGroups] = useState<GroupItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [listError, setListError] = useState<string | null>(null);

  const [newName, setNewName] = useState("");
  const [creating, setCreating] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [memberInputByGroup, setMemberInputByGroup] = useState<Record<string, string>>({});
  const [busyKey, setBusyKey] = useState<string | null>(null);
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);

  const loadData = useCallback(async () => {
    setLoading(true);
    setListError(null);
    try {
      const groupsData = await listGroups(token);
      setGroups(groupsData);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        onUnauthorized();
        return;
      }
      setListError(err instanceof Error ? err.message : "Failed to load groups");
    } finally {
      setLoading(false);
    }
  }, [token, onUnauthorized]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  const handleCreateGroup = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setFormError(null);
    setNotice(null);
    setCreating(true);

    try {
      const created = await createGroup(token, newName.trim());
      setGroups((prev) => [...prev, created].sort((a, b) => a.name.localeCompare(b.name)));
      setNewName("");
      setNotice(`Created Group "${created.name}"`);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        onUnauthorized();
        return;
      }
      setFormError(err instanceof Error ? err.message : "Failed to create Group");
    } finally {
      setCreating(false);
    }
  };

  const handleDeleteGroup = async (target: GroupItem) => {
    setNotice(null);
    setListError(null);
    setBusyKey(`delete:${target.id}`);

    try {
      await deleteGroup(token, target.id);
      setGroups((prev) => prev.filter((item) => item.id !== target.id));
      setConfirmDeleteId(null);
      setNotice(`Deleted Group "${target.name}"`);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        onUnauthorized();
        return;
      }
      setListError(err instanceof Error ? err.message : "Failed to delete Group");
    } finally {
      setBusyKey(null);
    }
  };

  const handleAddMember = async (group: GroupItem, rawIdentifier: string) => {
    const cleaned = rawIdentifier.trim();
    if (!cleaned) {
      return;
    }
    setNotice(null);
    setListError(null);
    setBusyKey(`add:${group.id}`);

    try {
      const updated = await addGroupMember(token, group.id, cleaned);
      setGroups((prev) => prev.map((item) => (item.id === updated.id ? updated : item)));
      setMemberInputByGroup((prev) => ({ ...prev, [group.id]: "" }));
      const added = updated.members.find((m) => m.username === cleaned || m.id === cleaned);
      setNotice(
        `Added "${added?.username ?? cleaned}"${added?.is_external ? " (external user)" : ""} to Group "${group.name}"`,
      );
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        onUnauthorized();
        return;
      }
      setListError(err instanceof Error ? err.message : "Failed to add member");
    } finally {
      setBusyKey(null);
    }
  };

  const handleRemoveMember = async (group: GroupItem, userId: string, username: string) => {
    setNotice(null);
    setListError(null);
    setBusyKey(`remove:${group.id}:${userId}`);

    try {
      await removeGroupMember(token, group.id, userId);
      setGroups((prev) =>
        prev.map((item) =>
          item.id === group.id
            ? { ...item, members: item.members.filter((m) => m.id !== userId) }
            : item,
        ),
      );
      setNotice(`Removed "${username}" from Group "${group.name}"`);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        onUnauthorized();
        return;
      }
      setListError(err instanceof Error ? err.message : "Failed to remove member");
    } finally {
      setBusyKey(null);
    }
  };

  return (
    <div className="space-y-6">
      <section className="rounded-2xl border border-slate-800 bg-slate-900/70 p-6">
        <div className="mb-4">
          <h2 className="text-base font-semibold text-white">New Group</h2>
          <p className="mt-1 text-xs text-slate-400">
            Create user groups synced to SpiceDB for batch authorization
          </p>
        </div>

        <form
          onSubmit={(e) => void handleCreateGroup(e)}
          className="grid gap-3 sm:grid-cols-[1fr_auto] sm:items-end"
        >
          <div>
            <label htmlFor="group-name" className="block text-xs font-medium text-slate-300">
              Group name
            </label>
            <input
              id="group-name"
              type="text"
              required
              minLength={1}
              maxLength={100}
              value={newName}
              onChange={(e) => setNewName(e.target.value)}
              placeholder="e.g. data-engineers"
              className="mt-1.5 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white placeholder-slate-500 outline-none transition focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/20"
            />
          </div>

          <button
            type="submit"
            disabled={creating}
            className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white transition hover:bg-indigo-500 disabled:cursor-not-allowed disabled:opacity-60"
          >
            {creating ? "Creating..." : "Create Group"}
          </button>
        </form>

        {formError && (
          <div className="mt-3 rounded-lg border border-rose-500/30 bg-rose-500/10 px-3.5 py-2 text-sm text-rose-200">
            {formError}
          </div>
        )}
        {notice && (
          <div className="mt-3 rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-3.5 py-2 text-sm text-emerald-200">
            {notice}
          </div>
        )}
      </section>

      <section className="rounded-2xl border border-slate-800 bg-slate-900/70 p-6">
        <div className="mb-4 flex items-center justify-between gap-4">
          <div>
            <h2 className="text-base font-semibold text-white">Groups & Members</h2>
            <p className="mt-1 text-xs text-slate-400">{groups.length} Group(s) in total</p>
          </div>
          <button
            type="button"
            onClick={() => void loadData()}
            disabled={loading}
            className="rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-200 transition hover:bg-slate-700 disabled:opacity-50"
          >
            {loading ? "Loading..." : "Refresh"}
          </button>
        </div>

        {listError && (
          <div className="mb-4 rounded-lg border border-rose-500/30 bg-rose-500/10 px-3.5 py-2.5 text-sm text-rose-200">
            {listError}
          </div>
        )}

        {loading && groups.length === 0 ? (
          <div className="rounded-xl border border-slate-800 bg-slate-950/30 px-4 py-8 text-center text-sm text-slate-400">
            Loading Groups...
          </div>
        ) : groups.length === 0 ? (
          <div className="rounded-xl border border-slate-800 bg-slate-950/30 px-4 py-8 text-center text-sm text-slate-400">
            No Groups yet. Create one using the form above
          </div>
        ) : (
          <div className="space-y-4">
            {groups.map((group) => {
              const memberIds = new Set(
                group.members.filter((m) => !m.is_external).map((m) => m.id),
              );
              const memberInput = memberInputByGroup[group.id] ?? "";
              const isConfirming = confirmDeleteId === group.id;
              const isDeleting = busyKey === `delete:${group.id}`;
              const isAdding = busyKey === `add:${group.id}`;

              return (
                <div
                  key={group.id}
                  className="rounded-xl border border-slate-800 bg-slate-950/40 p-4"
                >
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div>
                      <div className="flex items-center gap-2.5">
                        <h3 className="text-sm font-semibold text-white">{group.name}</h3>
                        <span className="rounded-full bg-slate-800 px-2 py-0.5 text-[11px] font-medium text-slate-300">
                          {group.members.length} member(s)
                        </span>
                      </div>
                      <p className="mt-1 font-mono text-[11px] text-slate-500">
                        {group.id} · Created {formatDateTime(group.created_at)}
                      </p>
                    </div>

                    <div>
                      {isConfirming ? (
                        <div className="inline-flex items-center gap-2">
                          <button
                            type="button"
                            disabled={isDeleting}
                            onClick={() => void handleDeleteGroup(group)}
                            className="rounded-md bg-rose-600 px-2.5 py-1 text-xs font-medium text-white transition hover:bg-rose-500 disabled:opacity-50"
                          >
                            {isDeleting ? "Deleting..." : "Confirm delete"}
                          </button>
                          <button
                            type="button"
                            disabled={isDeleting}
                            onClick={() => setConfirmDeleteId(null)}
                            className="rounded-md border border-slate-700 bg-slate-800 px-2.5 py-1 text-xs font-medium text-slate-300 transition hover:bg-slate-700"
                          >
                            Cancel
                          </button>
                        </div>
                      ) : (
                        <button
                          type="button"
                          onClick={() => setConfirmDeleteId(group.id)}
                          className="rounded-md border border-rose-500/30 bg-rose-500/10 px-2.5 py-1 text-xs font-medium text-rose-300 transition hover:bg-rose-500/20"
                        >
                          Delete Group
                        </button>
                      )}
                    </div>
                  </div>

                  <div className="mt-4 flex flex-wrap items-center gap-2">
                    {group.members.length === 0 ? (
                      <span className="text-xs text-slate-500">No members yet</span>
                    ) : (
                      group.members.map((member) => {
                        const isRemoving = busyKey === `remove:${group.id}:${member.id}`;
                        return (
                          <span
                            key={`${member.is_external ? "ext" : "int"}:${member.id}`}
                            className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium ${
                              member.is_external
                                ? "border-amber-500/35 bg-amber-500/10 text-amber-200"
                                : "border-indigo-500/30 bg-indigo-500/10 text-indigo-200"
                            }`}
                          >
                            <span>{member.username}</span>
                            {member.is_external && (
                              <span className="rounded bg-amber-500/20 px-1 py-0.5 text-[10px] font-semibold text-amber-300">
                                External
                              </span>
                            )}
                            <button
                              type="button"
                              disabled={isRemoving}
                              onClick={() =>
                                void handleRemoveMember(group, member.id, member.username)
                              }
                              title={`Remove ${member.username} from ${group.name}`}
                              className={`rounded-full px-1 transition hover:text-white disabled:opacity-50 ${
                                member.is_external
                                  ? "text-amber-300 hover:bg-amber-500/30"
                                  : "text-indigo-300 hover:bg-indigo-500/30"
                              }`}
                            >
                              ×
                            </button>
                          </span>
                        );
                      })
                    )}
                  </div>

                  <form
                    onSubmit={(e) => {
                      e.preventDefault();
                      void handleAddMember(group, memberInput);
                    }}
                    className="mt-4 flex flex-wrap items-center gap-2 border-t border-slate-800/80 pt-3"
                  >
                    <div className="min-w-[260px] flex-1">
                      <UserIdentifierCombobox
                        token={token}
                        value={memberInput}
                        onChange={(next) =>
                          setMemberInputByGroup((prev) => ({ ...prev, [group.id]: next }))
                        }
                        onUnauthorized={onUnauthorized}
                        ariaLabel={`Search or enter a user to add to ${group.name}`}
                        placeholder="Search platform users, or enter an external User ID / Email"
                        excludeIds={memberIds}
                        actionLabel="Add external user"
                        compact
                        disabled={isAdding}
                      />
                    </div>
                    <button
                      type="submit"
                      disabled={isAdding || !memberInput.trim()}
                      className="shrink-0 rounded-lg border border-indigo-500/40 bg-indigo-600/20 px-3 py-1.5 text-xs font-medium text-indigo-200 transition hover:bg-indigo-600/30 disabled:opacity-50"
                    >
                      {isAdding ? "Adding..." : "+ Add member"}
                    </button>
                  </form>
                </div>
              );
            })}
          </div>
        )}
      </section>
    </div>
  );
}
