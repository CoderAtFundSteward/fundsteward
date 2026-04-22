export interface User {
  id: string;
  email: string;
  full_name: string | null;
  is_active: boolean;
  is_superuser: boolean;
  company_id: string | null;
}

export interface Company {
  id: string;
  name: string;
  slug: string;
  description: string | null;
  subscription_status: string | null;
}

export interface CodatLinkResponse {
  link_url: string;
  codat_company_id: string;
}

export interface ConnectionStatus {
  id: string;
  codat_company_id: string;
  codat_connection_id: string | null;
  platform_key: string | null;
  status: "pending" | "linked" | "deauthorized" | string;
}

export interface Transaction {
  id: string;
  codat_transaction_id: string;
  date: string;
  description: string | null;
  amount: number;
  currency: string;
  transaction_type: string | null;
  category: string | null;
  account_name: string | null;
  codat_account_id: string | null;
  status: string;
  created_at: string;
  updated_at: string;
  is_debit: boolean;
  amount_formatted: string;
}

/** Matches backend PaginationMeta */
export interface PaginationMeta {
  total: number;
  page: number;
  page_size: number;
  pages: number;
  has_next: boolean;
  has_previous: boolean;
}

/** Matches backend PaginatedTransactions — items + meta wrapper */
export interface PaginatedTransactions {
  items: Transaction[];
  meta: PaginationMeta;
}

export interface CategoryBreakdown {
  category: string | null;
  transaction_count: number;
  total_amount: number;
  total_inflow: number;
  total_outflow: number;
}

/** Matches backend TransactionSummary */
export interface TransactionSummary {
  transaction_count: number;
  total_inflow: number;
  total_outflow: number;
  net_amount: number;
  earliest_date: string | null;
  latest_date: string | null;
  by_category: CategoryBreakdown[];
}

export interface TokenResponse {
  access_token: string;
  refresh_token: string;
  token_type: string;
}

export interface SyncStatus {
  task_id: string;
  /** Matches SyncLog.status: "queued" | "started" | "success" | "failed" | "skipped" | "partial" */
  status: "queued" | "started" | "success" | "failed" | "skipped" | "partial" | string;
  transactions_fetched: number;
  transactions_upserted: number;
  started_at: string | null;
  completed_at: string | null;
  duration_seconds: number | null;
  error_message: string | null;
}
