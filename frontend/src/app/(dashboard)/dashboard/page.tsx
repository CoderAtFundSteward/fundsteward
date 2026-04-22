"use client";

import { ArrowDownLeft, ArrowUpRight, RefreshCw, TrendingUp } from "lucide-react";
import { useRequireAuth } from "@/hooks/useAuth";
import { useTransactions, useTriggerSync, useSyncStatus } from "@/hooks/useTransactions";
import { useCompany } from "@/hooks/useCompany";
import { Card, CardContent, CardHeader } from "@/components/ui/Card";
import { Button } from "@/components/ui/Button";
import { formatCurrency } from "@/lib/utils";
import { useState } from "react";

export default function DashboardPage() {
  const { user } = useRequireAuth();
  const { data: company } = useCompany();
  const { data: txData } = useTransactions({ page: 1, page_size: 5 });
  const triggerSync = useTriggerSync();
  const [taskId, setTaskId] = useState<string | null>(null);
  const { data: syncStatus } = useSyncStatus(taskId);

  const transactions = txData?.items ?? [];
  const totalInflow = transactions
    .filter((t) => t.amount > 0)
    .reduce((s, t) => s + t.amount, 0);
  const totalOutflow = transactions
    .filter((t) => t.amount < 0)
    .reduce((s, t) => s + t.amount, 0);

  const handleSync = async () => {
    const result = await triggerSync.mutateAsync();
    setTaskId(result.task_id);
  };

  return (
    <div className="space-y-8">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold text-gray-900">
            {company ? company.name : "Dashboard"}
          </h1>
          <p className="mt-1 text-sm text-gray-500">
            Welcome back, {user?.full_name ?? user?.email}
          </p>
        </div>
        <div className="flex items-center gap-3">
          {syncStatus && syncStatus.status !== "SUCCESS" && syncStatus.status !== "FAILURE" && (
            <span className="text-sm text-gray-500 animate-pulse">Syncing…</span>
          )}
          {syncStatus?.status === "SUCCESS" && (
            <span className="text-sm text-green-600">
              ✓ Synced {syncStatus.result?.upserted ?? 0} records
            </span>
          )}
          <Button
            onClick={handleSync}
            loading={triggerSync.isPending}
            variant="secondary"
            size="sm"
          >
            <RefreshCw className="h-4 w-4" />
            Sync now
          </Button>
        </div>
      </div>

      {/* KPI cards */}
      <div className="grid grid-cols-1 gap-6 sm:grid-cols-3">
        <Card>
          <CardContent className="flex items-center gap-4 py-5">
            <div className="flex h-12 w-12 items-center justify-center rounded-xl bg-blue-50">
              <TrendingUp className="h-6 w-6 text-blue-600" />
            </div>
            <div>
              <p className="text-sm text-gray-500">Total transactions</p>
              <p className="text-2xl font-bold text-gray-900">{txData?.total ?? 0}</p>
            </div>
          </CardContent>
        </Card>
        <Card>
          <CardContent className="flex items-center gap-4 py-5">
            <div className="flex h-12 w-12 items-center justify-center rounded-xl bg-green-50">
              <ArrowUpRight className="h-6 w-6 text-green-600" />
            </div>
            <div>
              <p className="text-sm text-gray-500">Total inflow</p>
              <p className="text-2xl font-bold text-gray-900">{formatCurrency(totalInflow)}</p>
            </div>
          </CardContent>
        </Card>
        <Card>
          <CardContent className="flex items-center gap-4 py-5">
            <div className="flex h-12 w-12 items-center justify-center rounded-xl bg-red-50">
              <ArrowDownLeft className="h-6 w-6 text-red-600" />
            </div>
            <div>
              <p className="text-sm text-gray-500">Total outflow</p>
              <p className="text-2xl font-bold text-gray-900">
                {formatCurrency(Math.abs(totalOutflow))}
              </p>
            </div>
          </CardContent>
        </Card>
      </div>

      {/* Recent transactions */}
      <Card>
        <CardHeader>
          <h2 className="text-base font-semibold text-gray-900">Recent transactions</h2>
        </CardHeader>
        <CardContent className="p-0">
          {transactions.length === 0 ? (
            <div className="flex flex-col items-center gap-2 py-12 text-center">
              <p className="text-sm text-gray-500">No transactions yet.</p>
              <p className="text-xs text-gray-400">Connect QuickBooks and run a sync to populate data.</p>
            </div>
          ) : (
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-gray-100">
                  <th className="px-6 py-3 text-left text-xs font-medium uppercase tracking-wide text-gray-500">Date</th>
                  <th className="px-6 py-3 text-left text-xs font-medium uppercase tracking-wide text-gray-500">Description</th>
                  <th className="px-6 py-3 text-left text-xs font-medium uppercase tracking-wide text-gray-500">Category</th>
                  <th className="px-6 py-3 text-right text-xs font-medium uppercase tracking-wide text-gray-500">Amount</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-50">
                {transactions.map((t) => (
                  <tr key={t.id} className="hover:bg-gray-50 transition-colors">
                    <td className="px-6 py-3 text-gray-500">{t.date}</td>
                    <td className="px-6 py-3 text-gray-900 max-w-xs truncate">{t.description ?? "—"}</td>
                    <td className="px-6 py-3 text-gray-500">{t.category ?? "—"}</td>
                    <td className={`px-6 py-3 text-right font-medium ${t.amount >= 0 ? "text-green-600" : "text-red-600"}`}>
                      {formatCurrency(t.amount, t.currency)}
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
