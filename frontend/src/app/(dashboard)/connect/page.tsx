"use client";

import { useState } from "react";
import { ExternalLink, Link2, CheckCircle2, Clock, XCircle } from "lucide-react";
import { useRequireAuth } from "@/hooks/useAuth";
import { useCompany, useConnections, useInitiateCodatLink, useCreateCompany } from "@/hooks/useCompany";
import { Card, CardContent, CardHeader } from "@/components/ui/Card";
import { Button } from "@/components/ui/Button";
import { Badge, statusVariant } from "@/components/ui/Badge";

function ConnectionStatusIcon({ status }: { status: string }) {
  switch (status) {
    case "linked": return <CheckCircle2 className="h-5 w-5 text-green-500" />;
    case "pending": return <Clock className="h-5 w-5 text-yellow-500" />;
    default: return <XCircle className="h-5 w-5 text-red-400" />;
  }
}

export default function ConnectPage() {
  const { user } = useRequireAuth();
  const { data: company } = useCompany();
  const { data: connections } = useConnections();
  const initLink = useInitiateCodatLink();
  const createCompany = useCreateCompany();
  const [companyName, setCompanyName] = useState("");
  const [showCreate, setShowCreate] = useState(false);

  const hasLinked = connections?.some((c) => c.status === "linked") ?? false;

  const handleConnect = async () => {
    if (!company) return;
    const result = await initLink.mutateAsync();
    window.open(result.link_url, "_blank", "noopener,noreferrer");
  };

  const handleCreateCompany = async () => {
    if (!companyName.trim()) return;
    await createCompany.mutateAsync({ name: companyName });
    setShowCreate(false);
  };

  return (
    <div className="space-y-8 max-w-2xl">
      <div>
        <h1 className="text-2xl font-bold text-gray-900">Connect accounting</h1>
        <p className="mt-1 text-sm text-gray-500">
          Link your QuickBooks account to start syncing financial data.
        </p>
      </div>

      {/* Company setup */}
      {!company ? (
        <Card>
          <CardHeader>
            <h2 className="font-semibold text-gray-900">Step 1 — Create your company</h2>
          </CardHeader>
          <CardContent className="space-y-4">
            {!showCreate ? (
              <Button onClick={() => setShowCreate(true)}>Create company profile</Button>
            ) : (
              <div className="flex gap-3">
                <input
                  className="flex-1 rounded-lg border border-gray-300 px-3 py-2 text-sm focus:border-brand-500 focus:outline-none focus:ring-2 focus:ring-brand-500/20"
                  placeholder="Your company name"
                  value={companyName}
                  onChange={(e) => setCompanyName(e.target.value)}
                  onKeyDown={(e) => e.key === "Enter" && handleCreateCompany()}
                />
                <Button onClick={handleCreateCompany} loading={createCompany.isPending}>
                  Create
                </Button>
              </div>
            )}
          </CardContent>
        </Card>
      ) : (
        <Card>
          <CardContent className="flex items-center gap-3 py-4">
            <CheckCircle2 className="h-5 w-5 text-green-500 flex-shrink-0" />
            <div>
              <p className="font-medium text-gray-900">{company.name}</p>
              <p className="text-xs text-gray-400">Company profile active</p>
            </div>
          </CardContent>
        </Card>
      )}

      {/* Codat Link */}
      <Card>
        <CardHeader>
          <h2 className="font-semibold text-gray-900">Step 2 — Connect QuickBooks</h2>
        </CardHeader>
        <CardContent className="space-y-4">
          {hasLinked ? (
            <div className="flex items-center gap-3 rounded-xl bg-green-50 px-4 py-3">
              <CheckCircle2 className="h-5 w-5 text-green-600" />
              <p className="text-sm font-medium text-green-800">
                QuickBooks is connected and syncing
              </p>
            </div>
          ) : (
            <div className="flex items-center gap-4 rounded-xl border border-gray-200 bg-gray-50 px-5 py-4">
              <div className="flex h-12 w-12 items-center justify-center rounded-xl bg-white shadow-sm border border-gray-200">
                <Link2 className="h-6 w-6 text-brand-600" />
              </div>
              <div className="flex-1">
                <p className="font-medium text-gray-900">QuickBooks Online</p>
                <p className="text-xs text-gray-500">Connect via Codat secure Link</p>
              </div>
              <Button
                onClick={handleConnect}
                loading={initLink.isPending}
                disabled={!company}
              >
                <ExternalLink className="h-4 w-4" />
                Connect
              </Button>
            </div>
          )}

          {/* Connection list */}
          {connections && connections.length > 0 && (
            <div className="mt-4 space-y-2">
              <p className="text-xs font-medium uppercase tracking-wide text-gray-400">
                Connections
              </p>
              {connections.map((conn) => (
                <div key={conn.id} className="flex items-center justify-between rounded-lg border border-gray-100 px-4 py-3">
                  <div className="flex items-center gap-3">
                    <ConnectionStatusIcon status={conn.status} />
                    <div>
                      <p className="text-sm font-medium text-gray-900">
                        {conn.platform_key?.toUpperCase() ?? "Accounting"}
                      </p>
                      <p className="text-xs text-gray-400">{conn.codat_company_id}</p>
                    </div>
                  </div>
                  <Badge variant={statusVariant(conn.status)}>{conn.status}</Badge>
                </div>
              ))}
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
