"use client";

import { useState, useTransition } from "react";
import { Trash2 } from "lucide-react";

import { deleteProjectAction } from "@/app/actions/projects";
import { Button } from "@/components/ui/button";

interface DeleteProjectButtonProps {
  projectId: string;
  projectName: string;
}

export function DeleteProjectButton({
  projectId,
  projectName,
}: DeleteProjectButtonProps) {
  const [confirming, setConfirming] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [isPending, startTransition] = useTransition();

  function handleDelete() {
    setError(null);
    const formData = new FormData();
    formData.set("projectId", projectId);

    startTransition(async () => {
      const result = await deleteProjectAction(formData);
      if (!result.ok) {
        setError(result.error);
        setConfirming(false);
      }
    });
  }

  if (confirming) {
    return (
      <div className="flex items-center gap-1.5">
        <Button
          type="button"
          variant="destructive"
          size="sm"
          disabled={isPending}
          onClick={handleDelete}
        >
          {isPending ? "Deleting..." : "Confirm"}
        </Button>
        <Button
          type="button"
          variant="ghost"
          size="sm"
          disabled={isPending}
          onClick={() => setConfirming(false)}
        >
          Cancel
        </Button>
      </div>
    );
  }

  return (
    <div className="flex flex-col items-end gap-1">
      <Button
        type="button"
        variant="ghost"
        size="sm"
        aria-label={`Delete project ${projectName}`}
        onClick={() => setConfirming(true)}
      >
        <Trash2 className="size-3.5" aria-hidden="true" />
        <span className="sr-only sm:not-sr-only">Delete</span>
      </Button>
      {error ? (
        <span role="alert" className="text-[11px] text-destructive">
          {error}
        </span>
      ) : null}
    </div>
  );
}
