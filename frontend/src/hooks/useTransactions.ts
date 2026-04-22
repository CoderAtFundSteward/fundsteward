"use client";

import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import type { PaginatedTransactions, SyncStatus, TransactionSummary } from "@/types";

export interface TransactionFilters {
  page?: number;
  page_size?: number;
  date_from?: string;
  date_to?: string;
  category?: string;
  transaction_type?: "debit" | "credit";
  account_name?: string;
  status?: string;
  search?: string;
  amount_min?: number;
  amount_max?: number;
  sort_by?: "date" | "amount" | "category" | "description" | "created_at";
  sort_order?: "asc" | "desc";
}

function buildParams(filters: TransactionFilters): URLSearchParams {
  const params = new URLSearchParams();
  const entries = Object.entries(filters) as [string, string | number | undefined][];
  for (const [key, value] of entries) {
    if (value !== undefined && value !== null && value !== "") {
      params.set(key, String(value));
    }
  }
  return params;
}

export function useTransactions(filters: TransactionFilters = {}) {
  return useQuery<PaginatedTransactions>({
    queryKey: ["transactions", filters],
    queryFn: async () => {
      const params = buildParams(filters);
      const { data } = await api.get<PaginatedTransactions>(`/transactions?${params}`);
      return data;
    },
    placeholderData: (prev) => prev,
  });
}

export function useTransactionSummary(filters: Omit<TransactionFilters, "page" | "page_size"> = {}) {
  return useQuery<TransactionSummary>({
    queryKey: ["transactions-summary", filters],
    queryFn: async () => {
      const params = buildParams(filters);
      const { data } = await api.get<TransactionSummary>(`/transactions/summary?${params}`);
      return data;
    },
    staleTime: 2 * 60 * 1000,
  });
}

export function useTriggerSync() {
  return useMutation<{ task_id: string; status: string }, Error>({
    mutationFn: async () => {
      const { data } = await api.post("/transactions/sync");
      return data;
    },
    // Cache invalidation is handled by useSyncStatus when the task
    // reaches SUCCESS, avoiding the race condition of a fixed timeout.
  });
}

export function useSyncStatus(taskId: string | null) {
  const queryClient = useQueryClient();
  return useQuery<SyncStatus>({
    queryKey: ["sync-status", taskId],
    queryFn: async () => {
      const { data } = await api.get<SyncStatus>(`/transactions/sync/${taskId}`);
      return data;
    },
    enabled: !!taskId,
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      if (status === "success" || status === "failed") return false;
      return 2000;
    },
    // When the sync completes successfully, invalidate transaction data so
    // the list and summary reflect the newly upserted records.
    select: (data) => {
      if (data.status === "success") {
        queryClient.invalidateQueries({ queryKey: ["transactions"] });
        queryClient.invalidateQueries({ queryKey: ["transactions-summary"] });
      }
      return data;
    },
  });
}
