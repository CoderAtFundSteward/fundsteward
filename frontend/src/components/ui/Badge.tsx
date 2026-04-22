import { cn } from "@/lib/utils";

type BadgeVariant = "green" | "blue" | "yellow" | "red" | "gray";

const variantClasses: Record<BadgeVariant, string> = {
  green: "bg-green-100 text-green-800",
  blue: "bg-blue-100 text-blue-800",
  yellow: "bg-yellow-100 text-yellow-800",
  red: "bg-red-100 text-red-800",
  gray: "bg-gray-100 text-gray-700",
};

interface BadgeProps {
  variant?: BadgeVariant;
  children: React.ReactNode;
  className?: string;
}

export function Badge({ variant = "gray", children, className }: BadgeProps) {
  return (
    <span
      className={cn(
        "inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium",
        variantClasses[variant],
        className
      )}
    >
      {children}
    </span>
  );
}

export function statusVariant(status: string): BadgeVariant {
  switch (status.toLowerCase()) {
    case "linked": return "green";
    case "pending": return "yellow";
    case "deauthorized": return "red";
    case "active": return "blue";
    default: return "gray";
  }
}
