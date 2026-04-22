"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import type { Company, CodatLinkResponse, ConnectionStatus } from "@/types";

export function useCompany() {
  return useQuery<Company>({
    queryKey: ["company"],
    queryFn: async () => {
      const { data } = await api.get<Company>("/companies/me");
      return data;
    },
    retry: false,
  });
}

export function useCreateCompany() {
  const queryClient = useQueryClient();
  return useMutation<Company, Error, { name: string; description?: string }>({
    mutationFn: async (payload) => {
      const { data } = await api.post<Company>("/companies", payload);
      return data;
    },
    onSuccess: (company) => {
      queryClient.setQueryData(["company"], company);
      queryClient.invalidateQueries({ queryKey: ["me"] });
    },
  });
}

export function useConnections() {
  return useQuery<ConnectionStatus[]>({
    queryKey: ["connections"],
    queryFn: async () => {
      const { data } = await api.get<ConnectionStatus[]>("/connections");
      return data;
    },
  });
}

export function useInitiateCodatLink() {
  const queryClient = useQueryClient();
  return useMutation<CodatLinkResponse, Error>({
    mutationFn: async () => {
      const { data } = await api.post<CodatLinkResponse>("/connections/initiate");
      return data;
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["connections"] });
    },
  });
}
