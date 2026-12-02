"use client";

import { useActionState, useEffect, useRef, useState } from "react";
import { Plus, X } from "lucide-react";

import type { ProjectResponse } from "@frameforge/api-client";

import {
  createProjectAction,
  type ActionResult,
} from "@/app/actions/projects";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";

interface CreateProjectPanelProps {
  defaultOpen?: boolean;
}

export function CreateProjectPanel({
  defaultOpen = false,
}: CreateProjectPanelProps) {
  const [isOpen, setIsOpen] = useState(defaultOpen);
  const nameInputRef = useRef<HTMLInputElement>(null);

  const [state, formAction, isPending] = useActionState<
    ActionResult<ProjectResponse> | null,
    FormData
  >(createProjectAction, null);

  useEffect(() => {
    if (isOpen) {
      nameInputRef.current?.focus();
    }
  }, [isOpen]);

  useEffect(() => {
    if (!isOpen) return;
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        setIsOpen(false);
      }
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [isOpen]);

  return (
    <div>
      {!isOpen ? (
        <Button
          type="button"
          onClick={() => setIsOpen(true)}
          className="gap-1.5"
        >
          <Plus className="size-4" aria-hidden="true" />
          New project
        </Button>
      ) : (
        <section
          aria-label="Create new project"
          className="w-full rounded-lg border border-border bg-card p-5"
        >
          <div className="flex items-start justify-between gap-4">
            <div>
              <h2 className="text-base font-semibold tracking-tight text-card-foreground">
                New project
              </h2>
              <p className="mt-0.5 text-sm text-muted-foreground">
                Creates an immutable workspace targeting React, TypeScript, and
                Tailwind CSS.
              </p>
            </div>
            <Button
              type="button"
              variant="ghost"
              size="icon-sm"
              aria-label="Close new project form"
              onClick={() => setIsOpen(false)}
            >
              <X className="size-4" aria-hidden="true" />
            </Button>
          </div>

          <form action={formAction} className="mt-4 grid gap-4 sm:grid-cols-2">
            <div className="space-y-1.5">
              <Label htmlFor="project-name">Project name</Label>
              <Input
                ref={nameInputRef}
                id="project-name"
                name="name"
                type="text"
                required
                maxLength={160}
                placeholder="Pricing page v2"
                aria-describedby="project-name-hint"
              />
              <p id="project-name-hint" className="text-xs text-muted-foreground">
                1–160 characters
              </p>
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="project-description">
                Notes{" "}
                <span className="font-normal text-muted-foreground">
                  (optional)
                </span>
              </Label>
              <Textarea
                id="project-description"
                name="description"
                rows={1}
                maxLength={2000}
                placeholder="Desktop marketing screenshot reconstruction"
              />
            </div>

            {state && !state.ok ? (
              <p
                role="alert"
                className="sm:col-span-2 rounded-md border border-destructive/30 bg-destructive/10 px-3 py-2 text-xs text-destructive"
              >
                {state.error}
              </p>
            ) : null}

            <div className="flex flex-wrap items-center justify-end gap-2 sm:col-span-2">
              <Button
                type="button"
                variant="outline"
                onClick={() => setIsOpen(false)}
              >
                Cancel
              </Button>
              <Button type="submit" disabled={isPending}>
                {isPending ? "Creating project..." : "Create project"}
              </Button>
            </div>
          </form>
        </section>
      )}
    </div>
  );
}
