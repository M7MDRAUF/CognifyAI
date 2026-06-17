"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { ApiError } from "@/lib/api/client";
import { uploadDocument } from "@/lib/api/documents";
import { ALLOWED_EXTENSIONS, validateFileForUpload } from "@/lib/utils/validation";
import { cn } from "@/lib/utils";

export function UploadDropzone({ projectId }: { projectId: string }) {
  const queryClient = useQueryClient();
  const inputRef = useRef<HTMLInputElement>(null);
  const [error, setError] = useState<string | null>(null);
  const [isDragging, setIsDragging] = useState(false);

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

  const handleDragEnter = (event: React.DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    event.stopPropagation();
    setIsDragging(true);
  };

  const handleDragOver = (event: React.DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    event.stopPropagation();
    setIsDragging(true);
  };

  const handleDragLeave = (event: React.DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    event.stopPropagation();
    setIsDragging(false);
  };

  const handleDrop = (event: React.DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    event.stopPropagation();
    setIsDragging(false);
    handleFiles(event.dataTransfer.files);
  };

  const accept = ALLOWED_EXTENSIONS.map((extension) => `.${extension}`).join(",");

  return (
    <div
      role="region"
      aria-label="Upload area"
      onDragEnter={handleDragEnter}
      onDragOver={handleDragOver}
      onDragLeave={handleDragLeave}
      onDrop={handleDrop}
      className={cn(
        "rounded-lg border border-dashed p-6 text-center transition-colors",
        isDragging && "border-primary bg-primary/5",
      )}
    >
      <p className="text-sm text-muted-foreground">
        {isDragging
          ? "Drop your file here"
          : "Drag and drop a file here, or click to browse. PDF, TXT, Markdown, DOCX, CSV, or XLSX (max 25 MB)."}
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
