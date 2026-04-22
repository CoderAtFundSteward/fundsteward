"use client";

import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import type { PaginatedTransactions, SyncStatus } from "@/types";

interface TransactionFilters {
  page?: number;
  page_size?: number;
  category?: string;
  search?: string;
}

export function useTransactions(filters: TransactionFilters = {}) {
  return useQuery<PaginatedTransactions>({
    queryKey: ["transactions", filters],
    queryFn: async () => {
      const params = new URLSearchParams();
      if (filters.page) params.set("page", String(filters.page));
      if (filters.page_size) params.set("page_size", String(filters.page_size));
      if (filters.category) params.set("category", filters.category);
      if (filters.search) params.set("search", filters.search);
      const { data } = await api.get<PaginatedTransactions>(`/transactions?${params}`);
      return data;
    },
    placeholderData: (prev) => prev,
  });
}

export function useTriggerSync() {
  const queryClient = useQueryClient();
  return useMutation<{ task_id: string; status: string }, Error>({
    mutationFn: async () => {
      const { data } = await api.post("/transactions/sync");
      return data;
    },
    onSuccess: () => {
      setTimeout(() => {
        queryClient.invalidateQueries({ queryKey: ["transactions"] });
      }, 3000);
    },
  });
}

export function useSyncStatus(taskId: string | null) {
  return useQuery<SyncStatus>({
    queryKey: ["sync-status", taskId],
    queryFn: async () => {
      const { data } = await api.get<SyncStatus>(`/transactions/sync/${taskId}`);
      return data;
    },
    enabled: !!taskId,
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      if (status === "SUCCESS" || status === "FAILURE") return false;
      return 2000;
    },
  });
}
