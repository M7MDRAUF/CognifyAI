"use client";

import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { StageLatency } from "@/lib/types/evaluation";

export function StageLatencyBarChart({ stages }: { stages: StageLatency[] }) {
  const data = stages.map((stage) => ({
    agent: stage.agent_name,
    latency: Math.round(stage.average_latency_ms),
  }));

  return (
    <Card>
      <CardHeader>
        <CardTitle>Agent latency by stage</CardTitle>
      </CardHeader>
      <CardContent>
        <p className="sr-only">
          {data.map((stage) => `${stage.agent}: ${String(stage.latency)} ms`).join("; ") ||
            "No agent latency recorded."}
        </p>
        {data.length === 0 ? (
          <p className="text-sm text-muted-foreground">No agent activity yet.</p>
        ) : (
          <ResponsiveContainer width="100%" height={220}>
            <BarChart data={data}>
              <CartesianGrid strokeDasharray="3 3" />
              <XAxis dataKey="agent" />
              <YAxis />
              <Tooltip />
              <Bar dataKey="latency" fill="var(--chart-2)" />
            </BarChart>
          </ResponsiveContainer>
        )}
      </CardContent>
    </Card>
  );
}
