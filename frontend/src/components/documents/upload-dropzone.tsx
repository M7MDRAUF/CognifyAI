"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { ApiError } from "@/lib/api/client";
import { uploadDocument } from "@/lib/api/documents";
import { ALLOWED_EXTENSIONS, validateFileForUpload } from "@/lib/utils/validation";

export function UploadDropzone({ projectId }: { projectId: string }) {
  const queryClient = useQueryClient();
  const inputRef = useRef<HTMLInputElement>(null);
  const [error, setError] = useState<string | null>(null);

  const mutation = useMutation({
    mutationFn: (file: File) => uploadDocument(projectId, file),
    onSuccess: async () => {
      setError(null);
      await queryClient.invalidateQueries({ queryKey: ["documents", projectId] });
    },
    onError: (cause: unknown) => {
      setError(cause instanceof ApiError ? cause.message : "Upload failed.");
    },
  });

  const handleFiles = (files: FileList | null) => {
    if (files === null || files.length === 0) {
      return;
    }
    const file = files[0];
    if (file === undefined) {
      return;
    }
    const validation = validateFileForUpload(file);
    if (!validation.ok) {
      setError(validation.error);
      return;
    }
    mutation.mutate(file);
  };

  const accept = ALLOWED_EXTENSIONS.map((extension) => `.${extension}`).join(",");

  return (
    <div className="rounded-lg border border-dashed p-6 text-center">
      <p className="text-sm text-muted-foreground">
        Upload PDF, TXT, Markdown, DOCX, CSV, or XLSX files (max 25 MB each).
      </p>
      <input
        ref={inputRef}
        type="file"
        accept={accept}
        className="sr-only"
        aria-label="Upload document"
        onChange={(event) => {
          handleFiles(event.target.files);
          event.target.value = "";
        }}
      />
      <Button
        className="mt-4"
        disabled={mutation.isPending}
        onClick={() => inputRef.current?.click()}
      >
        {mutation.isPending ? "Uploading…" : "Choose file"}
      </Button>
      {error !== null && (
        <p role="alert" className="mt-3 text-sm text-destructive">
          {error}
        </p>
      )}
    </div>
  );
}
