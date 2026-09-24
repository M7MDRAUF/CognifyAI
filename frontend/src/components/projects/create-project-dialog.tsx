"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { createProject } from "@/lib/api/projects";
import { ApiError } from "@/lib/api/client";
import { useSubmitLock } from "@/lib/hooks/use-submit-lock";

const EMPTY_FORM = { name: "", description: "", domain: "", objective: "" };

export function CreateProjectDialog() {
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState(EMPTY_FORM);
  const [error, setError] = useState<string | null>(null);
  // FE-035: the name field itself is marked invalid, not only the form.
  const [nameInvalid, setNameInvalid] = useState(false);
  const formRef = useRef<HTMLFormElement>(null);
  const submitLock = useSubmitLock();

  const mutation = useMutation({
    mutationFn: createProject,
    onSuccess: async () => {
      setOpen(false);
      setForm(EMPTY_FORM);
      setError(null);
      await queryClient.invalidateQueries({ queryKey: ["projects"] });
    },
    onError: (cause: unknown) => {
      setError(cause instanceof ApiError ? cause.message : "Could not create the project.");
    },
    onSettled: submitLock.release,
  });

  const handleSubmit = (event: React.SyntheticEvent) => {
    event.preventDefault();
    if (form.name.trim() === "") {
      setError("Project name is required.");
      setNameInvalid(true);
      const field = formRef.current?.elements.namedItem("name");
      if (field instanceof HTMLInputElement) {
        field.focus();
      }
      return;
    }
    if (!submitLock.acquire()) {
      return;
    }
    mutation.mutate(form);
  };

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        // Every opening starts clean; a failure from an earlier attempt is not this one's (FE-027).
        if (next) {
          setError(null);
          setNameInvalid(false);
        }
        setOpen(next);
      }}
    >
      <DialogTrigger asChild>
        <Button>New project</Button>
      </DialogTrigger>
      <DialogContent>
        <form ref={formRef} onSubmit={handleSubmit} noValidate className="grid gap-4">
          <DialogHeader>
            <DialogTitle>Create project</DialogTitle>
            <DialogDescription>
              Group documents and decision questions under a single project.
            </DialogDescription>
          </DialogHeader>
          <div className="grid gap-2">
            <Label htmlFor="project-name">Name</Label>
            <Input
              id="project-name"
              name="name"
              required
              aria-invalid={nameInvalid ? true : undefined}
              aria-describedby={nameInvalid ? "create-project-error" : undefined}
              value={form.name}
              onChange={(event) => {
                setForm((current) => ({ ...current, name: event.target.value }));
                if (error !== null) setError(null);
                setNameInvalid(false);
              }}
            />
          </div>
          <div className="grid gap-2">
            <Label htmlFor="project-domain">Domain</Label>
            <Input
              id="project-domain"
              value={form.domain}
              onChange={(event) => {
                setForm((current) => ({ ...current, domain: event.target.value }));
              }}
            />
          </div>
          <div className="grid gap-2">
            <Label htmlFor="project-objective">Analysis objective</Label>
            <Input
              id="project-objective"
              value={form.objective}
              onChange={(event) => {
                setForm((current) => ({ ...current, objective: event.target.value }));
              }}
            />
          </div>
          <div className="grid gap-2">
            <Label htmlFor="project-description">Description</Label>
            <Textarea
              id="project-description"
              value={form.description}
              onChange={(event) => {
                setForm((current) => ({ ...current, description: event.target.value }));
              }}
            />
          </div>
          {error !== null && (
            <p id="create-project-error" role="alert" className="text-sm text-destructive">
              {error}
            </p>
          )}
          <DialogFooter>
            <Button type="submit" disabled={mutation.isPending}>
              {mutation.isPending ? "Creating…" : "Create project"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
