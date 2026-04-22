"use client";

import { useState } from "react";
import Link from "next/link";
import {
  ArrowDownLeft,
  ArrowUpRight,
  Link2,
  RefreshCw,
  TrendingUp,
  Activity,
} from "lucide-react";
import { useRequireAuth } from "@/hooks/useAuth";
import { useTransactions, useTransactionSummary, useTriggerSync, useSyncStatus } from "@/hooks/useTransactions";
import { useCompany, useConnections } from "@/hooks/useCompany";
import { Card, CardContent, CardHeader, CardFooter } from "@/components/ui/Card";
import { Button } from "@/components/ui/Button";
import { Badge, statusVariant } from "@/components/ui/Badge";
import { formatCurrency, formatDate } from "@/lib/utils";

function KpiCard({
  icon,
  iconBg,
  iconColor,
  label,
  value,
}: {
  icon: React.ReactNode;
  iconBg: string;
  iconColor: string;
  label: string;
  value: string;
}) {
  return (
    <Card>
      <CardContent className="flex items-center gap-4 py-5">
        <div className={`flex h-12 w-12 flex-shrink-0 items-center justify-center rounded-xl ${iconBg}`}>
          <span className={iconColor}>{icon}</span>
        </div>
        <div>
          <p className="text-sm text-gray-500">{label}</p>
          <p className="text-2xl font-bold text-gray-900">{value}</p>
        </div>
      </CardContent>
    </Card>
  );
}

export default function DashboardPage() {
  const { user } = useRequireAuth();
  const { data: company } = useCompany();
  const { data: connections } = useConnections();
  const { data: summary } = useTransactionSummary();
  const { data: txData } = useTransactions({ page: 1, page_size: 5, sort_by: "date", sort_order: "desc" });
  const triggerSync = useTriggerSync();
  const [taskId, setTaskId] = useState<string | null>(null);
  const { data: syncStatus } = useSyncStatus(taskId);

  const transactions = txData?.items ?? [];
  const hasLinkedConnection = connections?.some((c) => c.status === "linked") ?? false;

  const handleSync = async () => {
    const result = await triggerSync.mutateAsync();
    setTaskId(result.task_id);
  };

  const isSyncing =
    syncStatus &&
    syncStatus.status !== "success" &&
    syncStatus.status !== "failed";

  return (
    <div className="space-y-8">
      {/* Header */}
      <div className="flex items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-gray-900">
            {company ? company.name : "Dashboard"}
          </h1>
          <p className="mt-1 text-sm text-gray-500">
            Welcome back, {user?.full_name ?? user?.email}
          </p>
        </div>
        <div className="flex items-center gap-3">
          {isSyncing && (
            <span className="text-sm text-gray-500 animate-pulse">Syncing…</span>
          )}
          {syncStatus?.status === "success" && (
            <span className="text-sm font-medium text-green-600">
              ✓ Synced {syncStatus.transactions_upserted ?? 0} records
            </span>
          )}
          {syncStatus?.status === "failed" && (
            <span className="text-sm font-medium text-red-600">Sync failed</span>
          )}
          <Button
            onClick={handleSync}
            loading={triggerSync.isPending || !!isSyncing}
            variant="secondary"
            size="sm"
          >
            <RefreshCw className="h-4 w-4" />
            Sync now
          </Button>
        </div>
      </div>

      {/* QuickBooks connect banner */}
      {!hasLinkedConnection && (
        <div className="flex items-center justify-between rounded-xl border border-brand-200 bg-brand-50 px-5 py-4">
          <div className="flex items-center gap-3">
            <Link2 className="h-5 w-5 text-brand-600 flex-shrink-0" />
            <div>
              <p className="text-sm font-semibold text-brand-900">
                Connect your QuickBooks account
              </p>
              <p className="text-xs text-brand-700">
                Link your accounting data to start syncing transactions.
              </p>
            </div>
          </div>
          <Link href="/connect">
            <Button size="sm">Connect QuickBooks</Button>
          </Link>
        </div>
      )}

      {/* KPI cards — real totals from /transactions/summary */}
      <div className="grid grid-cols-1 gap-6 sm:grid-cols-2 lg:grid-cols-4">
        <KpiCard
          icon={<TrendingUp className="h-6 w-6" />}
          iconBg="bg-blue-50"
          iconColor="text-blue-600"
          label="Total transactions"
          value={String(summary?.transaction_count ?? txData?.meta?.total ?? 0)}
        />
        <KpiCard
          icon={<ArrowUpRight className="h-6 w-6" />}
          iconBg="bg-green-50"
          iconColor="text-green-600"
          label="Total inflow"
          value={formatCurrency(summary?.total_inflow ?? 0)}
        />
        <KpiCard
          icon={<ArrowDownLeft className="h-6 w-6" />}
          iconBg="bg-red-50"
          iconColor="text-red-600"
          label="Total outflow"
          value={formatCurrency(Math.abs(summary?.total_outflow ?? 0))}
        />
        <KpiCard
          icon={<Activity className="h-6 w-6" />}
          iconBg="bg-purple-50"
          iconColor="text-purple-600"
          label="Net amount"
          value={formatCurrency(summary?.net_amount ?? 0)}
        />
      </div>

      {/* Category breakdown */}
      {summary && summary.by_category.length > 0 && (
        <Card>
          <CardHeader>
            <h2 className="text-base font-semibold text-gray-900">Spending by category</h2>
          </CardHeader>
          <CardContent className="p-0">
            <div className="divide-y divide-gray-50">
              {summary.by_category.slice(0, 8).map((cat) => (
                <div
                  key={cat.category ?? "__none__"}
                  className="flex items-center justify-between px-6 py-3"
                >
                  <div className="flex items-center gap-3">
                    <span className="text-sm font-medium text-gray-800">
                      {cat.category ?? "Uncategorised"}
                    </span>
                    <Badge variant="gray">{cat.transaction_count}</Badge>
                  </div>
                  <span className={`text-sm font-semibold ${cat.total_amount >= 0 ? "text-green-600" : "text-red-600"}`}>
                    {formatCurrency(cat.total_amount)}
                  </span>
                </div>
              ))}
            </div>
          </CardContent>
          {summary.by_category.length > 8 && (
            <CardFooter>
              <Link href="/transactions" className="text-sm font-medium text-brand-600 hover:underline">
                View all categories →
              </Link>
            </CardFooter>
          )}
        </Card>
      )}

      {/* Recent transactions */}
      <Card>
        <CardHeader className="flex flex-row items-center justify-between">
          <h2 className="text-base font-semibold text-gray-900">Recent transactions</h2>
          <Link href="/transactions" className="text-sm font-medium text-brand-600 hover:underline">
            View all
          </Link>
        </CardHeader>
        <CardContent className="p-0">
          {transactions.length === 0 ? (
            <div className="flex flex-col items-center gap-2 py-12 text-center">
              <p className="text-sm text-gray-500">No transactions yet.</p>
              <p className="text-xs text-gray-400">
                Connect QuickBooks and run a sync to populate data.
              </p>
            </div>
          ) : (
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-gray-100">
                  <th className="px-6 py-3 text-left text-xs font-medium uppercase tracking-wide text-gray-500">
                    Date
                  </th>
                  <th className="px-6 py-3 text-left text-xs font-medium uppercase tracking-wide text-gray-500">
                    Description
                  </th>
                  <th className="px-6 py-3 text-left text-xs font-medium uppercase tracking-wide text-gray-500">
                    Category
                  </th>
                  <th className="px-6 py-3 text-left text-xs font-medium uppercase tracking-wide text-gray-500">
                    Type
                  </th>
                  <th className="px-6 py-3 text-right text-xs font-medium uppercase tracking-wide text-gray-500">
                    Amount
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-50">
                {transactions.map((t) => (
                  <tr key={t.id} className="transition-colors hover:bg-gray-50">
                    <td className="whitespace-nowrap px-6 py-3 text-gray-500">
                      {formatDate(t.date)}
                    </td>
                    <td className="max-w-xs truncate px-6 py-3 text-gray-900">
                      {t.description ?? "—"}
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
          )}
        </CardContent>
      </Card>
    </div>
  );
}
