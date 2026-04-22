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
  status: string;
}

export interface PaginatedTransactions {
  items: Transaction[];
  total: number;
  page: number;
  page_size: number;
  pages: number;
}

export interface TokenResponse {
  access_token: string;
  refresh_token: string;
  token_type: string;
}

export interface SyncStatus {
  task_id: string;
  status: "PENDING" | "STARTED" | "SUCCESS" | "FAILURE" | string;
  result: { upserted: number } | null;
}
