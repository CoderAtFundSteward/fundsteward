"use client";

import { useState, useRef } from "react";
import { Search, ChevronLeft, ChevronRight, Download, SlidersHorizontal } from "lucide-react";
import { useRequireAuth } from "@/hooks/useAuth";
import { useTransactions, useTriggerSync, useSyncStatus } from "@/hooks/useTransactions";
import { Card, CardContent, CardHeader, CardFooter } from "@/components/ui/Card";
import { Button } from "@/components/ui/Button";
import { Badge, statusVariant } from "@/components/ui/Badge";
import { formatCurrency, formatDate } from "@/lib/utils";

type SortBy = "date" | "amount" | "category" | "description" | "created_at";
type SortOrder = "asc" | "desc";

export default function TransactionsPage() {
  useRequireAuth();

  const [page, setPage] = useState(1);
  const [search, setSearch] = useState("");
  const [debouncedSearch, setDebouncedSearch] = useState("");
  const [sortBy, setSortBy] = useState<SortBy>("date");
  const [sortOrder, setSortOrder] = useState<SortOrder>("desc");
  const [txType, setTxType] = useState<"" | "debit" | "credit">("");
  const searchTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const triggerSync = useTriggerSync();
  const [taskId, setTaskId] = useState<string | null>(null);
  const { data: syncStatus } = useSyncStatus(taskId);

  const { data, isLoading, isFetching } = useTransactions({
    page,
    page_size: 50,
    search: debouncedSearch || undefined,
    sort_by: sortBy,
    sort_order: sortOrder,
    transaction_type: txType || undefined,
  });

  const handleSearchChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    setSearch(e.target.value);
    if (searchTimer.current) clearTimeout(searchTimer.current);
    searchTimer.current = setTimeout(() => {
      setDebouncedSearch(e.target.value);
      setPage(1);
    }, 400);
  };

  const handleSort = (col: SortBy) => {
    if (sortBy === col) {
      setSortOrder((o) => (o === "asc" ? "desc" : "asc"));
    } else {
      setSortBy(col);
      setSortOrder("desc");
    }
    setPage(1);
  };

  const handleSync = async () => {
    const result = await triggerSync.mutateAsync();
    setTaskId(result.task_id);
  };

  const meta = data?.meta;
  const isSyncing =
    syncStatus && syncStatus.status !== "success" && syncStatus.status !== "failed";

  const SortIcon = ({ col }: { col: SortBy }) =>
    sortBy === col ? (
      <span className="ml-1 text-brand-600">{sortOrder === "asc" ? "↑" : "↓"}</span>
    ) : null;

  return (
    <div className="space-y-6">
      {/* Page header */}
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold text-gray-900">Transactions</h1>
          <p className="mt-1 text-sm text-gray-500">
            {meta ? `${meta.total.toLocaleString()} total records` : "Loading…"}
          </p>
        </div>
        <div className="flex items-center gap-3">
          {isSyncing && (
            <span className="animate-pulse text-sm text-gray-500">Syncing…</span>
          )}
          {syncStatus?.status === "success" && (
            <span className="text-sm font-medium text-green-600">
              ✓ {syncStatus.transactions_upserted ?? 0} records synced
            </span>
          )}
          <Button
            variant="secondary"
            size="sm"
            onClick={handleSync}
            loading={triggerSync.isPending || !!isSyncing}
          >
            Sync now
          </Button>
        </div>
      </div>

      <Card>
        {/* Toolbar */}
        <CardHeader className="flex flex-wrap items-center gap-4">
          {/* Search */}
          <div className="relative flex-1 min-w-[200px] max-w-sm">
            <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-gray-400" />
            <input
              className="w-full rounded-lg border border-gray-300 pl-9 pr-4 py-2 text-sm focus:border-brand-500 focus:outline-none focus:ring-2 focus:ring-brand-500/20"
              placeholder="Search transactions…"
              value={search}
              onChange={handleSearchChange}
            />
          </div>

          {/* Type filter */}
          <div className="flex items-center gap-1 rounded-lg border border-gray-200 p-1">
            {(["", "credit", "debit"] as const).map((t) => (
              <button
                key={t}
                onClick={() => { setTxType(t); setPage(1); }}
                className={`rounded-md px-3 py-1 text-xs font-medium transition-colors ${
                  txType === t
                    ? "bg-brand-600 text-white"
                    : "text-gray-600 hover:bg-gray-100"
                }`}
              >
                {t === "" ? "All" : t.charAt(0).toUpperCase() + t.slice(1)}
              </button>
            ))}
          </div>

          <div className="ml-auto flex items-center gap-2 text-xs text-gray-400">
            <SlidersHorizontal className="h-3.5 w-3.5" />
            <span>Click column headers to sort</span>
          </div>
        </CardHeader>

        {/* Table */}
        <CardContent className="p-0">
          {isLoading ? (
            <div className="flex items-center justify-center py-16">
              <div className="h-8 w-8 animate-spin rounded-full border-4 border-brand-200 border-t-brand-600" />
            </div>
          ) : !data?.items.length ? (
            <div className="flex flex-col items-center gap-2 py-16 text-center">
              <p className="text-sm text-gray-500">No transactions found.</p>
              {debouncedSearch && (
                <button
                  className="text-xs text-brand-600 hover:underline"
                  onClick={() => { setSearch(""); setDebouncedSearch(""); }}
                >
                  Clear search
                </button>
              )}
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b border-gray-100">
                    <th
                      className="cursor-pointer select-none px-6 py-3 text-left text-xs font-medium uppercase tracking-wide text-gray-500 hover:text-gray-800"
                      onClick={() => handleSort("date")}
                    >
                      Date <SortIcon col="date" />
                    </th>
                    <th
                      className="cursor-pointer select-none px-6 py-3 text-left text-xs font-medium uppercase tracking-wide text-gray-500 hover:text-gray-800"
                      onClick={() => handleSort("description")}
                    >
                      Description <SortIcon col="description" />
                    </th>
                    <th className="px-6 py-3 text-left text-xs font-medium uppercase tracking-wide text-gray-500">
                      Account
                    </th>
                    <th
                      className="cursor-pointer select-none px-6 py-3 text-left text-xs font-medium uppercase tracking-wide text-gray-500 hover:text-gray-800"
                      onClick={() => handleSort("category")}
                    >
                      Category <SortIcon col="category" />
                    </th>
                    <th className="px-6 py-3 text-left text-xs font-medium uppercase tracking-wide text-gray-500">
                      Type
                    </th>
                    <th className="px-6 py-3 text-left text-xs font-medium uppercase tracking-wide text-gray-500">
                      Status
                    </th>
                    <th
                      className="cursor-pointer select-none px-6 py-3 text-right text-xs font-medium uppercase tracking-wide text-gray-500 hover:text-gray-800"
                      onClick={() => handleSort("amount")}
                    >
                      Amount <SortIcon col="amount" />
                    </th>
                  </tr>
                </thead>
                <tbody className={`divide-y divide-gray-50 ${isFetching ? "opacity-60" : ""}`}>
                  {data.items.map((t) => (
                    <tr key={t.id} className="transition-colors hover:bg-gray-50">
                      <td className="whitespace-nowrap px-6 py-3 text-gray-500">
                        {formatDate(t.date)}
                      </td>
                      <td className="max-w-xs truncate px-6 py-3 text-gray-900">
                        {t.description ?? "—"}
                      </td>
                      <td className="whitespace-nowrap px-6 py-3 text-gray-500">
                        {t.account_name ?? "—"}
                      </td>
                      <td className="px-6 py-3 text-gray-500">{t.category ?? "—"}</td>
                      <td className="px-6 py-3">
                        {t.transaction_type ? (
                          <Badge variant={t.transaction_type === "credit" ? "green" : "red"}>
                            {t.transaction_type}
                          </Badge>
                        ) : (
                          "—"
                        )}
                      </td>
                      <td className="px-6 py-3">
                        <Badge variant={statusVariant(t.status)}>{t.status}</Badge>
                      </td>
                      <td
                        className={`whitespace-nowrap px-6 py-3 text-right font-medium ${
                          t.amount >= 0 ? "text-green-600" : "text-red-600"
                        }`}
                      >
                        {t.amount_formatted ?? formatCurrency(t.amount, t.currency)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </CardContent>

        {/* Pagination */}
        {meta && meta.pages > 1 && (
          <CardFooter className="flex items-center justify-between">
            <p className="text-sm text-gray-500">
              Page {meta.page} of {meta.pages} &mdash; {meta.total.toLocaleString()} records
            </p>
            <div className="flex gap-2">
              <Button
                variant="secondary"
                size="sm"
                onClick={() => setPage((p) => Math.max(1, p - 1))}
                disabled={!meta.has_previous}
              >
                <ChevronLeft className="h-4 w-4" />
                Previous
              </Button>
              <Button
                variant="secondary"
                size="sm"
                onClick={() => setPage((p) => p + 1)}
                disabled={!meta.has_next}
              >
                Next
                <ChevronRight className="h-4 w-4" />
              </Button>
            </div>
          </CardFooter>
        )}
      </Card>
    </div>
  );
}
