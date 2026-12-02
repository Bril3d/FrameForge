"use client";

import { useRouter } from "next/navigation";
import { RotateCw } from "lucide-react";

import { Button } from "@/components/ui/button";

export function RetryButton({ label = "Retry" }: { label?: string }) {
  const router = useRouter();

  return (
    <Button
      type="button"
      variant="outline"
      size="sm"
      onClick={() => router.refresh()}
      className="gap-1.5"
    >
      <RotateCw className="size-3.5" aria-hidden="true" />
      {label}
    </Button>
  );
}
