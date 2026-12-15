import { useEffect, useRef, useState } from "react";
import { ApiError, listUsers, type User } from "@/lib/api";

interface UserIdentifierComboboxProps {
  token: string;
  value: string;
  onChange: (value: string) => void;
  onSelect?: (value: string) => void;
  onUnauthorized: () => void;
  id?: string;
  ariaLabel?: string;
  placeholder?: string;
  excludeIds?: Set<string>;
  actionLabel?: string;
  compact?: boolean;
  disabled?: boolean;
}

export function UserIdentifierCombobox({
  token,
  value,
  onChange,
  onSelect,
  onUnauthorized,
  id,
  ariaLabel,
  placeholder = "Search platform accounts, or enter an external User ID / Email",
  excludeIds,
  actionLabel = "Use as external user",
  compact = false,
  disabled = false,
}: UserIdentifierComboboxProps) {
  const [suggestions, setSuggestions] = useState<User[]>([]);
  const [searching, setSearching] = useState(false);
  const [dropdownOpen, setDropdownOpen] = useState(false);
  const comboboxRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const handleClickOutside = (event: MouseEvent) => {
      if (comboboxRef.current && !comboboxRef.current.contains(event.target as Node)) {
        setDropdownOpen(false);
      }
    };
    document.addEventListener("mousedown", handleClickOutside);
    return () => document.removeEventListener("mousedown", handleClickOutside);
  }, []);

  useEffect(() => {
    if (!dropdownOpen) {
      return;
    }
    let active = true;
    const timer = window.setTimeout(() => {
      setSearching(true);
      void listUsers(token, value)
        .then((matched) => {
          if (active) {
            setSuggestions(matched);
          }
        })
        .catch((err) => {
          if (active && err instanceof ApiError && err.status === 401) {
            onUnauthorized();
          }
        })
        .finally(() => {
          if (active) {
            setSearching(false);
          }
        });
    }, 150);

    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [dropdownOpen, value, token, onUnauthorized]);

  const filteredSuggestions = excludeIds
    ? suggestions.filter((u) => !excludeIds.has(u.id))
    : suggestions;

  const trimmed = value.trim();
  const hasExactMatch = suggestions.some(
    (u) => u.username.toLowerCase() === trimmed.toLowerCase() || u.id === trimmed,
  );

  const pickValue = (next: string) => {
    onChange(next);
    onSelect?.(next);
    setDropdownOpen(false);
  };

  return (
    <div ref={comboboxRef} className="relative w-full">
      <div className="relative">
        <input
          id={id}
          aria-label={ariaLabel}
          type="text"
          autoComplete="off"
          disabled={disabled}
          value={value}
          onFocus={() => setDropdownOpen(true)}
          onChange={(e) => {
            onChange(e.target.value);
            setDropdownOpen(true);
          }}
          placeholder={placeholder}
          className={`w-full rounded-lg border border-slate-700 bg-slate-950 pr-8 text-white placeholder-slate-500 outline-none transition focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/20 disabled:opacity-50 ${
            compact ? "px-3 py-1.5 text-xs" : "px-3 py-2 text-sm"
          }`}
        />
        {value && !disabled && (
          <button
            type="button"
            aria-label="Clear input"
            onClick={() => {
              onChange("");
              setDropdownOpen(true);
            }}
            className="absolute right-2 top-1/2 -translate-y-1/2 rounded px-1.5 py-0.5 text-xs text-slate-400 hover:bg-slate-800 hover:text-white"
          >
            ×
          </button>
        )}
      </div>

      {dropdownOpen && !disabled && (
        <div className="absolute z-30 mt-1.5 max-h-60 w-full overflow-y-auto rounded-xl border border-slate-700 bg-slate-900 shadow-2xl">
          {searching ? (
            <div className="px-3.5 py-2.5 text-xs text-slate-400">Searching users...</div>
          ) : (
            <>
              {filteredSuggestions.length > 0 ? (
                <div className="py-1">
                  <p className="px-3 py-1 text-[10px] font-medium uppercase tracking-wider text-slate-500">
                    Platform user
                  </p>
                  {filteredSuggestions.map((user) => (
                    <button
                      key={user.id}
                      type="button"
                      onClick={() => pickValue(user.username)}
                      className="flex w-full items-center justify-between gap-2 px-3 py-2 text-left text-xs text-slate-200 transition hover:bg-slate-800"
                    >
                      <div className="min-w-0">
                        <span className="font-medium text-white">{user.username}</span>
                        <p className="truncate font-mono text-[10px] text-slate-500">{user.id}</p>
                      </div>
                      {user.groups.length > 0 && (
                        <span className="shrink-0 text-[10px] text-slate-400">
                          {user.groups.map((g) => g.name).join(", ")}
                        </span>
                      )}
                    </button>
                  ))}
                </div>
              ) : (
                <div className="px-3 py-2 text-xs text-slate-500">No matching platform users</div>
              )}

              {trimmed && !hasExactMatch && (
                <div className="border-t border-slate-800 py-1">
                  <button
                    type="button"
                    onClick={() => pickValue(trimmed)}
                    className="flex w-full items-center justify-between gap-2 px-3 py-2 text-left text-xs text-amber-200 transition hover:bg-slate-800"
                  >
                    <span className="truncate">
                      {actionLabel}:<strong className="ml-1 font-mono text-white">{trimmed}</strong>
                    </span>
                    <span className="shrink-0 rounded-full border border-amber-500/30 bg-amber-500/10 px-2 py-0.5 text-[10px] text-amber-300">
                      External
                    </span>
                  </button>
                </div>
              )}
            </>
          )}
        </div>
      )}
    </div>
  );
}
